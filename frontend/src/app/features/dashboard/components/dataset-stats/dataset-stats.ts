import { CommonModule } from '@angular/common';
import { Component, Input, OnChanges, OnInit, SimpleChanges, inject, signal } from '@angular/core';
import { Subscription } from 'rxjs';

import {
  AnalyticsService,
  Contagens,
  FiltrosAnalytics,
} from '../../../../core/services/analytics.service';

interface Indicador {
  rotulo: string;
  dica: string;
  icone: string;
  cor: 'blue' | 'purple' | 'green' | 'orange';
  valor: (c: Contagens) => number;
}

/** Quantidades da base filtrada: registros, empenhos, unidades e órgãos. */
@Component({
  selector: 'app-dataset-stats',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './dataset-stats.html',
  styleUrl: './dataset-stats.scss',
})
export class DatasetStats implements OnInit, OnChanges {
  private readonly analytics = inject(AnalyticsService);
  private requisicao?: Subscription;

  @Input() filtros: FiltrosAnalytics = {};

  contagens = signal<Contagens | null>(null);
  carregando = signal(true);
  erro = signal(false);

  readonly indicadores: Indicador[] = [
    {
      rotulo: 'Registros',
      dica: 'Linhas de despesa carregadas (uma por favorecido em cada empenho)',
      icone: 'bi-database',
      cor: 'blue',
      valor: (c) => c.quantidade_registros,
    },
    {
      rotulo: 'Empenhos',
      dica: 'Empenhos distintos (ano + unidade orçamentária + número)',
      icone: 'bi-receipt',
      cor: 'purple',
      valor: (c) => c.quantidade_empenhos,
    },
    {
      rotulo: 'Unidades orçamentárias',
      dica: 'Unidades orçamentárias distintas',
      icone: 'bi-diagram-3',
      cor: 'green',
      valor: (c) => c.quantidade_unidades,
    },
    {
      rotulo: 'Órgãos',
      dica: 'Órgãos distintos',
      icone: 'bi-building',
      cor: 'orange',
      valor: (c) => c.quantidade_orgaos,
    },
  ];

  ngOnInit(): void {
    this.carregar();
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['filtros'] && !changes['filtros'].firstChange) {
      this.carregar();
    }
  }

  carregar(): void {
    this.requisicao?.unsubscribe();
    this.carregando.set(true);
    this.erro.set(false);

    this.requisicao = this.analytics.getContagens(this.filtros).subscribe({
      next: (dados) => {
        this.contagens.set(dados);
        this.carregando.set(false);
      },
      error: (error) => {
        console.error('Erro ao carregar contagens:', error);
        this.erro.set(true);
        this.carregando.set(false);
      },
    });
  }
}
