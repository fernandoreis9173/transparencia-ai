import { CommonModule } from '@angular/common';
import { Component, Input, OnChanges, OnInit, SimpleChanges, inject, signal } from '@angular/core';
import { ChartModule } from 'primeng/chart';
import { ChartData, ChartOptions, TooltipItem } from 'chart.js';
import { Subscription, forkJoin } from 'rxjs';

import {
  AnalyticsService,
  DespesaFavorecido,
  DespesaOrgao,
  DespesaUnidade,
  EvolucaoMensal,
  FiltrosAnalytics,
  ResumoFinanceiro,
  SituacaoPagamentoResumo,
} from '../../../../core/services/analytics.service';

const brl = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
const compacto = new Intl.NumberFormat('pt-BR', { notation: 'compact', maximumFractionDigits: 1 });
const inteiro = new Intl.NumberFormat('pt-BR');

function truncar(texto: string, max = 26): string {
  const limpo = (texto ?? '').trim() || 'Sem nome';
  return limpo.length > max ? `${limpo.slice(0, max - 1)}…` : limpo;
}

function numero(valor: unknown): number {
  const n = Number(valor);
  return Number.isFinite(n) ? n : 0;
}

/** Barras horizontais: nomes longos ficam legíveis, sem rotação. */
function opcoesBarraHorizontal(): ChartOptions<'bar'> {
  return {
    indexAxis: 'y',
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        callbacks: {
          title: (itens: TooltipItem<'bar'>[]) => itens[0]?.label ?? '',
          label: (item: TooltipItem<'bar'>) => ` ${brl.format(Number(item.parsed.x))}`,
        },
      },
    },
    scales: {
      x: {
        beginAtZero: true,
        ticks: { callback: (v) => compacto.format(Number(v)) },
      },
      y: { grid: { display: false }, ticks: { autoSkip: false, font: { size: 10 } } },
    },
  };
}

@Component({
  selector: 'app-expense-charts',
  standalone: true,
  imports: [CommonModule, ChartModule],
  templateUrl: './expense-charts.html',
  styleUrl: './expense-charts.scss',
})
export class ExpenseCharts implements OnInit, OnChanges {
  private readonly analytics = inject(AnalyticsService);
  private requisicao?: Subscription;

  carregando = signal(true);
  erro = signal(false);
  semDadosMensais = signal(false);

  unidadesData = signal<ChartData<'bar'>>({ labels: [], datasets: [] });
  orgaosData = signal<ChartData<'bar'>>({ labels: [], datasets: [] });
  favorecidosData = signal<ChartData<'bar'>>({ labels: [], datasets: [] });
  comparativoData = signal<ChartData<'bar'>>({ labels: [], datasets: [] });
  lineData = signal<ChartData<'line'>>({ labels: [], datasets: [] });
  doughnutData = signal<ChartData<'doughnut'>>({ labels: [], datasets: [] });
  anomaliasData = signal<ChartData<'doughnut'>>({ labels: [], datasets: [] });

  readonly barHorizontalOptions = opcoesBarraHorizontal();

  readonly comparativoOptions: ChartOptions<'bar'> = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        callbacks: {
          label: (item: TooltipItem<'bar'>) => ` ${brl.format(Number(item.parsed.y))}`,
        },
      },
    },
    scales: {
      x: { grid: { display: false } },
      y: { beginAtZero: true, ticks: { callback: (v) => compacto.format(Number(v)) } },
    },
  };

  readonly lineOptions: ChartOptions<'line'> = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { intersect: false, mode: 'index' },
    plugins: {
      legend: { display: true, position: 'bottom' },
      tooltip: {
        callbacks: {
          label: (item: TooltipItem<'line'>) =>
            ` ${item.dataset.label}: ${brl.format(Number(item.parsed.y))}`,
        },
      },
    },
    scales: {
      y: { beginAtZero: true, ticks: { callback: (v) => compacto.format(Number(v)) } },
    },
  };

  readonly doughnutOptions: ChartOptions<'doughnut'> = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { position: 'bottom' },
      tooltip: {
        callbacks: {
          label: (item: TooltipItem<'doughnut'>) =>
            ` ${item.label}: ${inteiro.format(Number(item.parsed))} registros`,
        },
      },
    },
  };

  @Input() filtros: FiltrosAnalytics = {};

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['filtros'] && !changes['filtros'].firstChange) {
      this.carregarGraficos();
    }
  }

  ngOnInit(): void {
    this.carregarGraficos();
  }

  carregarGraficos(): void {
    this.requisicao?.unsubscribe();
    this.carregando.set(true);
    this.erro.set(false);

    this.requisicao = forkJoin({
      unidades: this.analytics.getUnidades(this.filtros),
      orgaos: this.analytics.getOrgaos(this.filtros),
      mensal: this.analytics.getEvolucaoMensal(this.filtros),
      pagamentos: this.analytics.getSituacaoPagamento(this.filtros),
      favorecidos: this.analytics.getFavorecidos(10, this.filtros),
      resumo: this.analytics.getResumo(this.filtros),
    }).subscribe({
      next: (r) => {
        this.montarUnidades(r.unidades);
        this.montarOrgaos(r.orgaos);
        this.montarFavorecidos(r.favorecidos);
        this.montarComparativo(r.resumo);
        this.montarAnomalias(r.resumo);
        this.montarLinha(r.mensal);
        this.montarRosca(r.pagamentos);

        this.semDadosMensais.set(this.lineData().labels?.length === 0);
        this.carregando.set(false);
      },
      error: (error) => {
        console.error('[Gráficos] Erro ao consultar a API:', error);
        this.erro.set(true);
        this.carregando.set(false);
      },
    });
  }

  tentarNovamente(): void {
    this.carregarGraficos();
  }

  private barrasHorizontais(
    itens: { nome: string; valor: number }[],
    rotulo: string,
    cor: string,
  ): ChartData<'bar'> {
    return {
      labels: itens.map((i) => truncar(i.nome)),
      datasets: [
        { data: itens.map((i) => i.valor), label: rotulo, backgroundColor: cor, borderRadius: 4 },
      ],
    };
  }

  private montarUnidades(linhas: DespesaUnidade[]): void {
    const dados = linhas
      .map((l) => ({ nome: l.nome_uo, valor: numero(l.total_empenhado) }))
      .sort((a, b) => b.valor - a.valor)
      .slice(0, 8);

    this.unidadesData.set(this.barrasHorizontais(dados, 'Total empenhado (R$)', '#2563eb'));
  }

  private montarOrgaos(linhas: DespesaOrgao[]): void {
    const dados = linhas
      .map((l) => ({ nome: l.nome_orgao, valor: numero(l.total_empenhado) }))
      .sort((a, b) => b.valor - a.valor)
      .slice(0, 8);

    this.orgaosData.set(this.barrasHorizontais(dados, 'Total empenhado (R$)', '#7c3aed'));
  }

  private montarFavorecidos(linhas: DespesaFavorecido[]): void {
    const dados = linhas
      .map((l) => ({ nome: l.nome_favorecido, valor: numero(l.total_empenhado) }))
      .sort((a, b) => b.valor - a.valor)
      .slice(0, 10);

    this.favorecidosData.set(this.barrasHorizontais(dados, 'Total empenhado (R$)', '#0d9488'));
  }

  /** Mantém empenhado, liquidado e pago como valores distintos. */
  private montarComparativo(resumo: ResumoFinanceiro): void {
    this.comparativoData.set({
      labels: ['Empenhado', 'Liquidado', 'Pago', 'Pago (restos a pagar)'],
      datasets: [
        {
          data: [
            numero(resumo.total_empenhado),
            numero(resumo.total_liquidado),
            numero(resumo.total_pago),
            numero(resumo.total_pago_restos_a_pagar),
          ],
          label: 'Valor (R$)',
          backgroundColor: ['#2563eb', '#f59e0b', '#16a34a', '#94a3b8'],
          borderRadius: 5,
        },
      ],
    });
  }

  private montarAnomalias(resumo: ResumoFinanceiro): void {
    const anomalias = numero(resumo.quantidade_anomalias);
    const demais = Math.max(numero(resumo.quantidade_empenhos) - anomalias, 0);

    this.anomaliasData.set({
      labels: ['Sinalizados para análise', 'Sem sinalização'],
      datasets: [
        {
          data: [anomalias, demais],
          label: 'Registros',
          backgroundColor: ['#e11d48', '#cbd5e1'],
          borderWidth: 2,
          borderColor: '#ffffff',
        },
      ],
    });
  }

  private montarLinha(linhas: EvolucaoMensal[]): void {
    const dados = linhas
      .map((linha) => {
        const mes = String(linha.mes ?? '');
        const [ano, numeroMes] = mes.split('-').map(Number);

        const nomeMes =
          ano && numeroMes
            ? new Date(ano, numeroMes - 1, 1).toLocaleDateString('pt-BR', {
                month: 'short',
                year: '2-digit',
              })
            : mes;

        return {
          mes: nomeMes,
          data: mes,
          empenhado: numero(linha.total_empenhado),
          liquidado: numero(linha.total_liquidado),
          pago: numero(linha.total_pago),
        };
      })
      .filter((item) => /^\d{4}-\d{2}-\d{2}$/.test(item.data))
      .sort((a, b) => a.data.localeCompare(b.data));

    this.lineData.set({
      labels: dados.map((item) => item.mes),
      datasets: [
        {
          data: dados.map((item) => item.empenhado),
          label: 'Empenhado',
          borderColor: '#2563eb',
          backgroundColor: '#2563eb',
          tension: 0.3,
        },
        {
          data: dados.map((item) => item.liquidado),
          label: 'Liquidado',
          borderColor: '#f59e0b',
          backgroundColor: '#f59e0b',
          tension: 0.3,
        },
        {
          data: dados.map((item) => item.pago),
          label: 'Pago',
          borderColor: '#16a34a',
          backgroundColor: '#16a34a',
          tension: 0.3,
        },
      ],
    });
  }

  private montarRosca(linhas: SituacaoPagamentoResumo[]): void {
    const nomes: Record<string, string> = {
      NAO_PAGO: 'Não pago',
      PAGO: 'Pago',
      PAGAMENTO_PARCIAL: 'Pagamento parcial',
    };

    const cores: Record<string, string> = {
      NAO_PAGO: '#f59e0b',
      PAGO: '#16a34a',
      PAGAMENTO_PARCIAL: '#8b5cf6',
    };

    this.doughnutData.set({
      labels: linhas.map((l) => nomes[l.situacao_pagamento] ?? l.situacao_pagamento),
      datasets: [
        {
          data: linhas.map((l) => numero(l.quantidade_empenhos)),
          label: 'Quantidade de registros',
          backgroundColor: linhas.map((l) => cores[l.situacao_pagamento] ?? '#94a3b8'),
          borderWidth: 2,
          borderColor: '#ffffff',
        },
      ],
    });
  }
}
