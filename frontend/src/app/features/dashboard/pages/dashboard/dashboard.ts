import { Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { Subject, debounceTime } from 'rxjs';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { SelectModule } from 'primeng/select';
import { ToggleSwitchModule } from 'primeng/toggleswitch';

import { FinancialSummary } from '../../components/financial-summary/financial-summary';
import { ExpenseCharts } from '../../components/expense-charts/expense-charts';
import { ExpenseTable } from '../../components/expense-table/expense-table';
import { DatasetStats } from '../../components/dataset-stats/dataset-stats';
import { RankingTables } from '../../components/ranking-tables/ranking-tables';
import { AnomaliasTable } from '../../components/anomalias-table/anomalias-table';
import { AiChat } from '../../../chat/ai-chat/ai-chat';
import { FiltrosChat } from '../../../../core/services/chat.service';
import { AnalyticsService } from '../../../../core/services/analytics.service';

interface Opcao<T> {
  label: string;
  value: T;
}

function filtrosIniciais(): FiltrosChat {
  return {
    ano_exercicio: 2025,
    cod_uo: null,
    nome_favorecido: null,
    situacao_pagamento: null,
    apenas_anomalias: false,
  };
}

@Component({
  selector: 'app-dashboard',
  standalone: true,
  imports: [
    FormsModule,
    ButtonModule,
    InputTextModule,
    SelectModule,
    ToggleSwitchModule,
    DatasetStats,
    FinancialSummary,
    ExpenseCharts,
    AiChat,
    ExpenseTable,
    RankingTables,
    AnomaliasTable,
  ],
  templateUrl: './dashboard.html',
  styleUrl: './dashboard.scss',
})
export class Dashboard implements OnInit {
  private readonly analytics = inject(AnalyticsService);
  private readonly favorecidoDigitado$ = new Subject<void>();

  filtrosChat: FiltrosChat = filtrosIniciais();

  readonly opcoesAno: Opcao<number | null>[] = [
    { label: 'Todos os anos', value: null },
    { label: '2025', value: 2025 },
  ];

  readonly opcoesSituacao: Opcao<FiltrosChat['situacao_pagamento']>[] = [
    { label: 'Todas as situações', value: null },
    { label: 'Não pago', value: 'NAO_PAGO' },
    { label: 'Pagamento parcial', value: 'PAGAMENTO_PARCIAL' },
    { label: 'Pago', value: 'PAGO' },
  ];

  opcoesUo = signal<Opcao<string>[]>([]);
  carregandoUo = signal(false);

  constructor() {
    // Evita uma requisição por tecla ao filtrar por favorecido.
    this.favorecidoDigitado$
      .pipe(debounceTime(500), takeUntilDestroyed(inject(DestroyRef)))
      .subscribe(() => this.aplicarFiltros());
  }

  ngOnInit(): void {
    this.carregarUnidades();
  }

  /** Lista de UOs para o filtro, vinda de /unidades (sem filtros). */
  private carregarUnidades(): void {
    this.carregandoUo.set(true);

    this.analytics.getUnidades().subscribe({
      next: (unidades) => {
        const porCodigo = new Map<string, string>();

        for (const u of unidades) {
          if (!porCodigo.has(u.cod_uo)) {
            porCodigo.set(u.cod_uo, u.nome_uo);
          }
        }

        this.opcoesUo.set(
          [...porCodigo]
            .map(([codigo, nome]) => ({ label: `${codigo} - ${nome}`, value: codigo }))
            .sort((a, b) => a.label.localeCompare(b.label, 'pt-BR')),
        );
        this.carregandoUo.set(false);
      },
      error: (error) => {
        console.error('Erro ao carregar unidades orçamentárias:', error);
        this.carregandoUo.set(false);
      },
    });
  }

  limparFiltros(): void {
    this.filtrosChat = filtrosIniciais();
  }

  aoDigitarFavorecido(): void {
    this.favorecidoDigitado$.next();
  }

  aplicarFiltros(): void {
    // Nova referência para que os componentes filhos (ngOnChanges) recarreguem.
    this.filtrosChat = { ...this.filtrosChat };
  }
}
