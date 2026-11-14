import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, timeout } from 'rxjs';


import { API_BASE_URL } from '../api.config';

export interface FiltrosChat {
  ano_exercicio?: number | null;
  cod_uo?: string | null;
  nome_favorecido?: string | null;
  situacao_pagamento?:
    | 'NAO_PAGO'
    | 'PAGAMENTO_PARCIAL'
    | 'PAGO'
    | null;
  apenas_anomalias?: boolean | null;
}

export interface PerguntaChatRequest {
  pergunta: string;
  filtros?: FiltrosChat;
  conversa_id?: string;
  mensagem_id?: string;
}

/** Tempo máximo de espera pela resposta do assistente (a API tem fallback próprio). */
export const TEMPO_LIMITE_CHAT_MS = 60_000;

export type EtapaChatId = 'consulta' | 'gemini' | 'openai' | 'postgresql';
export type EstadoEtapa = 'verificando' | 'indisponivel' | 'pulado' | 'respondido';

/** Eventos enviados por POST /api/chat/perguntar/stream (uma linha JSON cada). */
export type EventoChat =
  | { evento: 'status'; etapa: EtapaChatId; estado: EstadoEtapa; detalhe?: string | null }
  | { evento: 'resultado'; dados: PerguntaChatResponse }
  | { evento: 'erro'; status: number; detalhe: string };

export interface MensagemHistoricoApi {
  id: string;
  pergunta: string;
  resposta: string | null;
  provedor: string | null;
  aviso: string | null;
  erro: string | null;
  intencao: string | null;
  dados: Record<string, unknown>[];
  quantidade_resultados: number | null;
  total_pendentes: number | null;
  criada_em: number;
  consulta?: {
    intencao?: string;
    limite?: number | null;
    deslocamento?: number;
    linhas?: number;
    total?: number | null;
  } | null;
}

export interface ConversaHistoricoApi {
  id: string;
  titulo: string;
  criada_em: number;
  atualizada_em: number;
  total_mensagens: number;
  mensagens?: MensagemHistoricoApi[];
}

export interface PerguntaChatResponse {
  resposta: string;
  provedor: string;
  intencao: string;
  quantidade_resultados: number;
  total_pendentes?: number | null;
  /** Total de registros da consulta (ignora a paginação), quando conhecido. */
  total_resultados?: number | null;
  /** Posição inicial desta página (0 = primeira). */
  deslocamento?: number;
  dados: Record<string, unknown>[];
  aviso: string | null;
  conversa_id?: string;
  mensagem_id?: string;
}

@Injectable({
  providedIn: 'root'
})
export class ChatService {
  private readonly http = inject(HttpClient);

  private readonly apiUrl = `${API_BASE_URL}/api/chat`;

  perguntar(
    pergunta: string,
    filtros: FiltrosChat = {},
    conversaId?: string,
    mensagemId?: string
  ): Observable<PerguntaChatResponse> {
    const payload: PerguntaChatRequest = {
      pergunta: pergunta.trim(),
      filtros,
      conversa_id: conversaId,
      mensagem_id: mensagemId
    };

    return this.http
      .post<PerguntaChatResponse>(`${this.apiUrl}/perguntar`, payload)
      .pipe(timeout(TEMPO_LIMITE_CHAT_MS));
  }

  /**
   * Faz a pergunta recebendo o andamento (Gemini, GPT, PostgreSQL) enquanto a
   * resposta é preparada. Termina com um evento 'resultado' ou 'erro'.
   */
  perguntarComAndamento(
    pergunta: string,
    filtros: FiltrosChat = {},
    conversaId?: string,
    mensagemId?: string
  ): Observable<EventoChat> {
    return new Observable<EventoChat>((assinante) => {
      const controle = new AbortController();
      let expirou = false;

      const relogio = setTimeout(() => {
        expirou = true;
        controle.abort();
      }, TEMPO_LIMITE_CHAT_MS);

      const payload: PerguntaChatRequest = {
        pergunta: pergunta.trim(),
        filtros,
        conversa_id: conversaId,
        mensagem_id: mensagemId
      };

      (async () => {
        const resposta = await fetch(`${this.apiUrl}/perguntar/stream`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          signal: controle.signal
        });

        if (!resposta.ok || !resposta.body) {
          let detalhe = '';
          try {
            detalhe = (await resposta.json())?.detail ?? '';
          } catch {
            // corpo sem JSON
          }
          assinante.next({ evento: 'erro', status: resposta.status, detalhe });
          assinante.complete();
          return;
        }

        const leitor = resposta.body.getReader();
        const decodificador = new TextDecoder();
        let pendente = '';

        for (;;) {
          const { done, value } = await leitor.read();

          if (done) {
            break;
          }

          pendente += decodificador.decode(value, { stream: true });
          const linhas = pendente.split(String.fromCharCode(10));
          pendente = linhas.pop() ?? '';

          for (const linha of linhas) {
            if (linha.trim()) {
              assinante.next(JSON.parse(linha) as EventoChat);
            }
          }
        }

        if (pendente.trim()) {
          assinante.next(JSON.parse(pendente) as EventoChat);
        }

        assinante.complete();
      })()
        .catch((erro) => {
          if (expirou) {
            const e = new Error('tempo esgotado');
            e.name = 'TimeoutError';
            assinante.error(e);
          } else if (erro?.name !== 'AbortError') {
            assinante.error(erro);
          }
        })
        .finally(() => clearTimeout(relogio));

      // Cancelar a assinatura interrompe a requisição.
      return () => {
        clearTimeout(relogio);
        controle.abort();
      };
    });
  }

  /** Conversas salvas no servidor, da mais recente para a mais antiga. */
  listarConversas(limite = 30, incluirMensagens = true): Observable<ConversaHistoricoApi[]> {
    return this.http.get<ConversaHistoricoApi[]>(`${this.apiUrl}/conversas`, {
      params: { limite, incluir_mensagens: incluirMensagens }
    });
  }

  excluirConversa(id: string): Observable<void> {
    return this.http.delete<void>(`${this.apiUrl}/conversas/${encodeURIComponent(id)}`);
  }

  excluirTodasConversas(): Observable<void> {
    return this.http.delete<void>(`${this.apiUrl}/conversas`);
  }
}
