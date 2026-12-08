import { DatePipe, DecimalPipe } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  HostListener,
  Input,
  computed,
  effect,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';

import {
  ChatService,
  EventoChat,
  FiltrosChat,
  PerguntaChatResponse,
} from '../../../core/services/chat.service';
import { ChatHistoryService, EtapaChat, MensagemChat } from '../../../core/services/chat-history.service';
import { ExportRelatorioService, FormatoRelatorio } from '../../../core/services/export-relatorio.service';
import { MarkdownPipe } from './markdown.pipe';

/**
 * Assistente flutuante: um botão fixo no canto direito abre um painel lateral,
 * que pode ser expandido ou minimizado. O componente permanece montado, então
 * minimizar não perde a conversa; as conversas também ficam salvas no navegador.
 */
@Component({
  selector: 'app-ai-chat',
  standalone: true,
  imports: [FormsModule, DatePipe, DecimalPipe, MarkdownPipe],
  styleUrl: './ai-chat.scss',
  templateUrl: './ai-chat.html',
})
export class AiChat {
  private readonly chatService = inject(ChatService);
  private readonly historico = inject(ChatHistoryService);
  private readonly exportador = inject(ExportRelatorioService);

  @Input() filtros: FiltrosChat = {};

  private readonly areaMensagens = viewChild<ElementRef<HTMLElement>>('areaMensagens');

  pergunta = '';
  carregando = signal(false);
  erroGeral = signal('');

  aberto = signal(false);
  expandido = signal(false);
  vendoHistorico = signal(false);
  naoLidas = signal(0);
  /** Identifica o relatório em geração ("<mensagem>:<formato>"). */
  exportando = signal<string | null>(null);
  erroExportacao = signal('');

  readonly conversas = this.historico.conversas;
  readonly conversaAtiva = this.historico.ativa;
  readonly mensagens = computed(() => this.conversaAtiva()?.mensagens ?? []);

  constructor() {
    // Mantém a rolagem no fim quando chegam novas mensagens.
    effect(() => {
      this.mensagens();
      this.vendoHistorico();
      setTimeout(() => {
        const el = this.areaMensagens()?.nativeElement;
        if (el) {
          el.scrollTop = el.scrollHeight;
        }
      });
    });

    // Com o chat aberto, a página vira uma coluna ao lado do painel: a barra de
    // rolagem da página fica à esquerda do chat e a do chat, à direita (ver styles.scss).
    effect(() => {
      const aberto = this.aberto();
      const largura = this.expandido() ? 'min(960px, 62vw)' : '430px';

      document.body.classList.toggle('chat-aberto', aberto);
      document.body.style.setProperty('--chat-largura', largura);
    });

    inject(DestroyRef).onDestroy(() => {
      document.body.classList.remove('chat-aberto');
      document.body.style.removeProperty('--chat-largura');
    });
  }

  @HostListener('document:keydown.escape')
  aoPressionarEsc(): void {
    if (this.aberto()) {
      this.minimizar();
    }
  }

  abrir(): void {
    this.aberto.set(true);
    this.naoLidas.set(0);
  }

  minimizar(): void {
    this.aberto.set(false);
  }

  alternarExpandido(): void {
    this.expandido.update((v) => !v);
  }

  alternarHistorico(): void {
    this.vendoHistorico.update((v) => !v);
  }

  novaConversa(): void {
    this.historico.nova();
    this.vendoHistorico.set(false);
    this.erroGeral.set('');
  }

  abrirConversa(id: string): void {
    this.historico.ativar(id);
    this.vendoHistorico.set(false);
  }

  excluirConversa(id: string, evento: Event): void {
    evento.stopPropagation();
    this.historico.excluir(id);
  }

  limparHistorico(): void {
    if (confirm('Apagar todas as conversas salvas neste navegador?')) {
      this.historico.limparTudo();
    }
  }

  enviarPergunta(): void {
    const perguntaAtual = this.pergunta.trim();

    if (!perguntaAtual || this.carregando()) {
      return;
    }

    this.erroGeral.set('');
    this.pergunta = '';
    this.carregando.set(true);
    this.vendoHistorico.set(false);

    const { conversaId, mensagemId } = this.historico.adicionarPergunta(perguntaAtual);

    const atualizar = (parcial: Partial<MensagemChat>) =>
      this.historico.atualizarMensagem(conversaId, mensagemId, parcial);

    atualizar({ filtros: { ...this.filtros } });

    // Andamento: cada etapa (consulta, Gemini, GPT, PostgreSQL) entra na lista
    // e muda de estado; a lista some quando a resposta chega.
    const etapas: EtapaChat[] = [];

    const registrarEtapa = (etapa: EtapaChat) => {
      const i = etapas.findIndex((e) => e.id === etapa.id);

      if (i >= 0) {
        etapas[i] = etapa;
      } else {
        etapas.push(etapa);
      }

      atualizar({ etapas: [...etapas] });
    };

    const concluir = (resultado: PerguntaChatResponse) => {
      atualizar({
        etapas: undefined,
        resposta: this.formatarResposta(resultado.resposta),
        provedor: resultado.provedor,
        aviso: resultado.aviso,
        dados: resultado.dados ?? [],
        intencao: resultado.intencao,
        quantidadeResultados: resultado.quantidade_resultados,
        totalPendentes: resultado.total_pendentes,
        totalResultados: resultado.total_resultados ?? null,
        deslocamento: resultado.deslocamento ?? 0,
        carregando: false,
      });

      this.carregando.set(false);
      this.avisarSeMinimizado();
    };

    const falhar = (mensagem: string) => {
      atualizar({ etapas: undefined, carregando: false, erro: mensagem });
      this.carregando.set(false);
      this.avisarSeMinimizado();
    };

    let finalizado = false;

    this.chatService
      .perguntarComAndamento(perguntaAtual, this.filtros, conversaId, mensagemId)
      .subscribe({
        next: (evento: EventoChat) => {
          if (evento.evento === 'status') {
            registrarEtapa({ id: evento.etapa, estado: evento.estado, detalhe: evento.detalhe });
          } else if (evento.evento === 'resultado') {
            finalizado = true;
            concluir(evento.dados);
          } else {
            finalizado = true;
            falhar(
              typeof evento.detalhe === 'string' && evento.detalhe
                ? evento.detalhe
                : 'Não foi possível consultar o assistente. Tente novamente.',
            );
          }
        },
        error: (erro) => {
          finalizado = true;
          falhar(this.mensagemDeErro(erro));
        },
        complete: () => {
          if (!finalizado) {
            falhar('A conexão com a API foi encerrada antes da resposta. Tente novamente.');
          }
        },
      });
  }

  /** Texto de cada etapa do andamento exibido enquanto a resposta é preparada. */
  textoEtapa(etapa: EtapaChat): string {
    const nomes: Record<string, string> = {
      gemini: 'Gemini',
      openai: 'GPT (OpenAI)',
    };

    const nome = nomes[etapa.id] ?? '';
    const detalhe = etapa.detalhe ? ` (${etapa.detalhe})` : '';

    if (etapa.id === 'consulta') {
      return etapa.estado === 'respondido'
        ? 'Dados consultados no PostgreSQL'
        : 'Consultando os dados no PostgreSQL...';
    }

    if (etapa.id === 'postgresql') {
      return etapa.estado === 'respondido'
        ? 'Resposta montada com os dados do PostgreSQL'
        : 'Montando a resposta com os dados do PostgreSQL...';
    }

    switch (etapa.estado) {
      case 'verificando':
        return `Verificando no ${nome}...`;
      case 'indisponivel':
        return `${nome} indisponível${detalhe}`;
      case 'pulado':
        return `${nome} ignorado${detalhe}`;
      case 'respondido':
        return `Respondido pelo ${nome}`;
    }
  }

  private mensagemDeErro(erro: unknown): string {
    const e = erro as { name?: string; status?: number; error?: { detail?: unknown } };

    if (e?.name === 'TimeoutError') {
      return 'A resposta demorou mais que o esperado. Tente novamente em instantes.';
    }

    if (e?.status === 0) {
      return 'Não foi possível conectar à API. Verifique se o servidor está em execução.';
    }

    if (typeof e?.error?.detail === 'string') {
      return e.error.detail;
    }

    return 'Não foi possível consultar o assistente. Tente novamente.';
  }

  private avisarSeMinimizado(): void {
    if (!this.aberto()) {
      this.naoLidas.update((n) => n + 1);
    }
  }

  private formatarResposta(valor: unknown): string {
    if (typeof valor === 'string') {
      return valor;
    }

    if (valor == null) {
      return '';
    }

    if (Array.isArray(valor)) {
      return valor.map((item) => this.formatarResposta(item)).join('\n\n');
    }

    if (typeof valor === 'object' && 'resposta' in valor) {
      return this.formatarResposta((valor as { resposta: unknown }).resposta);
    }

    return JSON.stringify(valor, null, 2);
  }

  /**
   * Só apresenta a tabela quando os dados contêm registros individuais
   * de empenhos, evitando tabelas inadequadas para respostas agregadas.
   */
  temTabelaEmpenhos(mensagem: MensagemChat): boolean {
    return Boolean(
      mensagem.dados?.length && mensagem.dados.some((item) => item['num_empenho'] != null),
    );
  }

  /**
   * Para consultas com tabela, troca a resposta longa da IA por um resumo
   * curto, evitando listar os mesmos empenhos duas vezes.
   */
  respostaExibida(mensagem: MensagemChat): string {
    if (!this.temTabelaEmpenhos(mensagem)) {
      return mensagem.resposta ?? '';
    }

    const quantidade =
      mensagem.dados?.filter((item) => item['num_empenho'] != null).length ?? 0;
    const inicio = (mensagem.deslocamento ?? 0) + 1;
    const fim = (mensagem.deslocamento ?? 0) + quantidade;
    const total = mensagem.totalResultados ?? mensagem.totalPendentes ?? null;
    const n = (valor: number) => new Intl.NumberFormat('pt-BR').format(valor);
    const faixa =
      total != null ? `${n(inicio)} a ${n(fim)} de ${n(total)}` : `${n(quantidade)}`;

    switch (mensagem.intencao) {
      case 'situacao_pagamento':
        return total != null
          ? `Exibindo os empenhos ${faixa} com pagamento pendente.`
          : `A consulta retornou ${n(quantidade)} registro(s) de empenhos para análise. Confira os detalhes na tabela abaixo.`;

      case 'maiores_empenhos':
        return `Exibindo os empenhos ${faixa}, ordenados pelo valor empenhado.`;

      case 'anomalias':
        return `Exibindo os registros ${faixa} sinalizados para análise, ordenados pela maior diferença entre liquidado e empenhado. Essa diferença é um indicador para investigação, não uma comprovação de irregularidade.`;

      default:
        return mensagem.resposta ?? '';
    }
  }

  /** O botão "ver mais" aparece só na última tabela da conversa, quando ainda há registros. */
  podeVerMais(mensagem: MensagemChat): boolean {
    const total = mensagem.totalResultados ?? mensagem.totalPendentes ?? null;

    if (total == null || !this.temTabelaEmpenhos(mensagem) || this.carregando()) {
      return false;
    }

    const exibidos = (mensagem.deslocamento ?? 0) + (mensagem.dados?.length ?? 0);
    const ultimaTabela = [...this.mensagens()].reverse().find((m) => this.temTabelaEmpenhos(m));

    return exibidos < total && ultimaTabela?.id === mensagem.id;
  }

  restantes(mensagem: MensagemChat): number {
    const total = mensagem.totalResultados ?? mensagem.totalPendentes ?? 0;
    return Math.max(total - ((mensagem.deslocamento ?? 0) + (mensagem.dados?.length ?? 0)), 0);
  }

  verMais(): void {
    this.pergunta = 'mostre mais 10';
    this.enviarPergunta();
  }

  private tituloRelatorio(mensagem: MensagemChat): string {
    switch (mensagem.intencao) {
      case 'anomalias':
        return 'Registros sinalizados para análise';
      case 'maiores_empenhos':
        return 'Maiores empenhos';
      case 'situacao_pagamento':
        return 'Empenhos por situação de pagamento';
      default:
        return 'Consulta de despesas';
    }
  }

  private descricaoFiltros(filtros?: FiltrosChat): string {
    if (!filtros) {
      return 'Filtros: não registrados';
    }

    const nomes: Record<string, string> = {
      NAO_PAGO: 'Não pago',
      PAGAMENTO_PARCIAL: 'Pagamento parcial',
      PAGO: 'Pago',
    };

    const partes = [
      filtros.ano_exercicio != null ? `Ano ${filtros.ano_exercicio}` : null,
      filtros.cod_uo ? `UO ${filtros.cod_uo}` : null,
      filtros.nome_favorecido ? `Favorecido "${filtros.nome_favorecido}"` : null,
      filtros.situacao_pagamento ? `Situação: ${nomes[filtros.situacao_pagamento]}` : null,
      filtros.apenas_anomalias ? 'Apenas registros sinalizados' : null,
    ].filter((p): p is string => p !== null);

    return `Filtros: ${partes.length ? partes.join(' · ') : 'nenhum'}`;
  }

  async baixarRelatorio(mensagem: MensagemChat, formato: FormatoRelatorio): Promise<void> {
    if (this.exportando()) {
      return;
    }

    const linhas = (mensagem.dados ?? []).filter((item) => item['num_empenho'] != null);
    const total = mensagem.totalResultados ?? mensagem.totalPendentes ?? null;
    const inicio = (mensagem.deslocamento ?? 0) + 1;
    const fim = (mensagem.deslocamento ?? 0) + linhas.length;

    this.erroExportacao.set('');
    this.exportando.set(`${mensagem.id}:${formato}`);

    try {
      await this.exportador.baixar(formato, {
        titulo: this.tituloRelatorio(mensagem),
        descricao: [
          `Pergunta: ${mensagem.pergunta}`,
          total != null
            ? `Registros exibidos: ${inicio} a ${fim} de ${total}`
            : `Registros exibidos: ${linhas.length}`,
          this.descricaoFiltros(mensagem.filtros),
          'Fonte: Portal da Transparência do Estado de São Paulo (base carregada no PostgreSQL).',
        ],
        linhas,
        observacoes:
          mensagem.intencao === 'anomalias'
            ? [
                'Registros sinalizados têm valor liquidado maior que o empenhado. A sinalização indica necessidade de verificação e não comprova, por si só, irregularidade ou fraude.',
              ]
            : [],
      });
    } catch (erro) {
      console.error('Erro ao gerar o relatório:', erro);
      this.erroExportacao.set('Não foi possível gerar o relatório. Tente novamente.');
    } finally {
      this.exportando.set(null);
    }
  }

  formatarMoeda(valor: unknown): string {
    const numero = Number(valor ?? 0);

    if (!Number.isFinite(numero)) {
      return '—';
    }

    return new Intl.NumberFormat('pt-BR', {
      style: 'currency',
      currency: 'BRL',
    }).format(numero);
  }

  formatarDiferenca(item: Record<string, unknown>): string {
    const empenhado = Number(item['vl_empenhado'] ?? 0);
    const liquidado = Number(item['vl_liquidado'] ?? 0);

    return this.formatarMoeda(liquidado - empenhado);
  }

  nomeProvedor(provedor?: string): string {
    const nomes: Record<string, string> = {
      gemini: 'Gemini',
      openai: 'GPT (OpenAI)',
      ollama: 'Ollama',
      postgresql: 'PostgreSQL (consulta direta)',
      postgresql_fallback: 'Resposta local do PostgreSQL',
    };

    return provedor ? nomes[provedor] ?? provedor : 'Provedor não informado';
  }

  rastrearMensagem(_: number, mensagem: MensagemChat): string {
    return mensagem.id;
  }
}
