import { Injectable, computed, inject, signal } from '@angular/core';

import { ChatService, ConversaHistoricoApi, EstadoEtapa, EtapaChatId, FiltrosChat } from './chat.service';

/** Andamento de uma etapa enquanto a resposta é preparada (não é salvo no histórico). */
export interface EtapaChat {
  id: EtapaChatId;
  estado: EstadoEtapa;
  detalhe?: string | null;
}

export interface MensagemChat {
  id: string;
  pergunta: string;
  resposta?: string;
  provedor?: string;
  aviso?: string | null;
  erro?: string;
  carregando: boolean;
  etapas?: EtapaChat[];
  intencao?: string;
  dados?: Record<string, unknown>[];
  quantidadeResultados?: number;
  totalPendentes?: number | null;
  totalResultados?: number | null;
  deslocamento?: number;
  /** Filtros usados na pergunta (aparecem no relatório baixado). */
  filtros?: FiltrosChat;
}

export interface Conversa {
  id: string;
  titulo: string;
  criadaEm: number;
  atualizadaEm: number;
  mensagens: MensagemChat[];
}

const CHAVE_STORAGE = 'transparencia-ai.chat.conversas.v1';
const MAX_CONVERSAS = 30;
const MAX_MENSAGENS = 60;

function novoId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

/**
 * Guarda as conversas do assistente. O estado vive em memória (sobrevive a
 * minimizar o chat) e é copiado para o localStorage (sobrevive a recarregar).
 */
@Injectable({ providedIn: 'root' })
export class ChatHistoryService {
  private readonly _conversas = signal<Conversa[]>([]);
  private readonly _ativaId = signal<string | null>(null);

  /** Conversas que já têm mensagens, da mais recente para a mais antiga. */
  readonly conversas = computed(() =>
    this._conversas()
      .filter((c) => c.mensagens.length > 0)
      .sort((a, b) => b.atualizadaEm - a.atualizadaEm),
  );

  readonly ativa = computed(
    () => this._conversas().find((c) => c.id === this._ativaId()) ?? null,
  );

  private readonly api = inject(ChatService);

  /** Verdadeiro enquanto o histórico do servidor está sendo carregado. */
  readonly sincronizando = signal(false);

  constructor() {
    this.carregar();

    if (!this.ativa()) {
      this.nova();
    }

    this.sincronizar();
  }

  /**
   * Recupera as conversas salvas no servidor (por exemplo, após limpar o
   * navegador ou em outro computador) e as combina com as locais. Se o
   * servidor estiver indisponível, segue só com o que está no navegador.
   */
  sincronizar(): void {
    this.sincronizando.set(true);

    this.api.listarConversas(30, true).subscribe({
      next: (remotas) => {
        this.mesclar(remotas);
        this.sincronizando.set(false);
      },
      error: () => this.sincronizando.set(false),
    });
  }

  private mesclar(remotas: ConversaHistoricoApi[]): void {
    const convertidas: Conversa[] = remotas.map((r) => ({
      id: r.id,
      titulo: r.titulo,
      criadaEm: r.criada_em * 1000,
      atualizadaEm: r.atualizada_em * 1000,
      mensagens: (r.mensagens ?? []).map((m) => ({
        id: m.id,
        pergunta: m.pergunta,
        resposta: m.resposta ?? undefined,
        provedor: m.provedor ?? undefined,
        aviso: m.aviso,
        erro: m.erro ?? undefined,
        intencao: m.intencao ?? undefined,
        dados: m.dados ?? [],
        quantidadeResultados: m.quantidade_resultados ?? undefined,
        totalPendentes: m.total_pendentes,
        totalResultados: m.consulta?.total ?? null,
        deslocamento: m.consulta?.deslocamento ?? 0,
        carregando: false,
      })),
    }));

    this._conversas.update((locais) => {
      const porId = new Map(locais.map((c) => [c.id, c]));

      for (const remota of convertidas) {
        const local = porId.get(remota.id);

        // Substitui pela versão do servidor, exceto quando a local tem mais
        // mensagens (por exemplo, uma pergunta ainda em andamento).
        if (!local || remota.mensagens.length >= local.mensagens.length) {
          porId.set(remota.id, remota);
        }
      }

      return [...porId.values()];
    });

    this.salvar();
  }

  /** Inicia uma conversa vazia (reaproveita a atual se ainda estiver vazia). */
  nova(): void {
    const atual = this.ativa();

    if (atual && atual.mensagens.length === 0) {
      return;
    }

    const agora = Date.now();
    const conversa: Conversa = {
      id: novoId(),
      titulo: 'Nova conversa',
      criadaEm: agora,
      atualizadaEm: agora,
      mensagens: [],
    };

    this._conversas.update((lista) => [...lista.filter((c) => c.mensagens.length > 0), conversa]);
    this._ativaId.set(conversa.id);
    this.salvar();
  }

  ativar(id: string): void {
    if (this._conversas().some((c) => c.id === id)) {
      this._ativaId.set(id);
      this.salvar();
    }
  }

  excluir(id: string): void {
    this._conversas.update((lista) => lista.filter((c) => c.id !== id));
    this.api.excluirConversa(id).subscribe({ error: () => undefined });

    if (this._ativaId() === id) {
      this._ativaId.set(null);
      this.nova();
    }

    this.salvar();
  }

  limparTudo(): void {
    this.api.excluirTodasConversas().subscribe({ error: () => undefined });
    this._conversas.set([]);
    this._ativaId.set(null);
    this.nova();
  }

  /** Acrescenta uma pergunta à conversa ativa e devolve os ids para atualizar depois. */
  adicionarPergunta(pergunta: string): { conversaId: string; mensagemId: string } {
    const conversa = this.ativa()!;
    const mensagem: MensagemChat = { id: novoId(), pergunta, carregando: true };

    this.alterarConversa(conversa.id, (c) => ({
      ...c,
      titulo: c.mensagens.length === 0 ? this.gerarTitulo(pergunta) : c.titulo,
      mensagens: [...c.mensagens, mensagem].slice(-MAX_MENSAGENS),
    }));

    return { conversaId: conversa.id, mensagemId: mensagem.id };
  }

  /** Atualiza uma mensagem pelo id, mesmo que o usuário tenha trocado de conversa. */
  atualizarMensagem(conversaId: string, mensagemId: string, parcial: Partial<MensagemChat>): void {
    this.alterarConversa(conversaId, (c) => ({
      ...c,
      mensagens: c.mensagens.map((m) => (m.id === mensagemId ? { ...m, ...parcial } : m)),
    }));
  }

  private alterarConversa(id: string, fn: (c: Conversa) => Conversa): void {
    this._conversas.update((lista) =>
      lista.map((c) => (c.id === id ? { ...fn(c), atualizadaEm: Date.now() } : c)),
    );
    this.salvar();
  }

  private gerarTitulo(pergunta: string): string {
    const limpo = pergunta.replace(/\s+/g, ' ').trim();
    return limpo.length > 60 ? `${limpo.slice(0, 57)}...` : limpo;
  }

  private carregar(): void {
    try {
      const bruto = globalThis.localStorage?.getItem(CHAVE_STORAGE);

      if (!bruto) {
        return;
      }

      const dados = JSON.parse(bruto) as { conversas?: Conversa[]; ativaId?: string | null };

      const conversas = (dados.conversas ?? []).map((c) => ({
        ...c,
        // Respostas que estavam em andamento ao recarregar a página não chegam mais.
        mensagens: c.mensagens.map((m) =>
          m.carregando
            ? { ...m, carregando: false, erro: 'A resposta foi interrompida. Envie a pergunta novamente.' }
            : m,
        ),
      }));

      this._conversas.set(conversas);
      this._ativaId.set(dados.ativaId ?? null);
    } catch {
      // Armazenamento indisponível ou corrompido: começa sem histórico.
    }
  }

  private salvar(): void {
    try {
      const conversas = this._conversas()
        .filter((c) => c.mensagens.length > 0)
        .sort((a, b) => b.atualizadaEm - a.atualizadaEm)
        .slice(0, MAX_CONVERSAS);

      globalThis.localStorage?.setItem(
        CHAVE_STORAGE,
        JSON.stringify({ conversas, ativaId: this._ativaId() }),
      );
    } catch {
      // Cota excedida ou modo privado: mantém apenas em memória.
    }
  }
}
