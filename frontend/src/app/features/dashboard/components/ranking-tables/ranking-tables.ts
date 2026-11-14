import { CommonModule } from '@angular/common';
import { Component, Input, OnChanges, OnInit, SimpleChanges, inject, signal } from '@angular/core';
import { Subscription, forkJoin } from 'rxjs';
import { ButtonModule } from 'primeng/button';
import { IconFieldModule } from 'primeng/iconfield';
import { InputIconModule } from 'primeng/inputicon';
import { InputTextModule } from 'primeng/inputtext';
import { TableModule } from 'primeng/table';
import { TabsModule } from 'primeng/tabs';

import {
  AnalyticsService,
  DespesaFavorecido,
  DespesaOrgao,
  DespesaUnidade,
  FiltrosAnalytics,
  LIMITE_MAXIMO_API,
} from '../../../../core/services/analytics.service';

/** Tabelas agregadas (órgãos, unidades e favorecidos), com busca, ordenação e paginação. */
@Component({
  selector: 'app-ranking-tables',
  standalone: true,
  imports: [
    CommonModule,
    TableModule,
    TabsModule,
    ButtonModule,
    IconFieldModule,
    InputIconModule,
    InputTextModule,
  ],
  templateUrl: './ranking-tables.html',
  styleUrl: './ranking-tables.scss',
})
export class RankingTables implements OnInit, OnChanges {
  private readonly analytics = inject(AnalyticsService);
  private requisicao?: Subscription;

  readonly limiteFavorecidos = LIMITE_MAXIMO_API;

  @Input() filtros: FiltrosAnalytics = {};

  orgaos = signal<DespesaOrgao[]>([]);
  unidades = signal<DespesaUnidade[]>([]);
  favorecidos = signal<DespesaFavorecido[]>([]);
  carregando = signal(true);
  erro = signal(false);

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

    this.requisicao = forkJoin({
      orgaos: this.analytics.getOrgaos(this.filtros),
      unidades: this.analytics.getUnidades(this.filtros),
      favorecidos: this.analytics.getFavorecidos(this.limiteFavorecidos, this.filtros),
    }).subscribe({
      next: (r) => {
        this.orgaos.set(r.orgaos);
        this.unidades.set(r.unidades);
        this.favorecidos.set(r.favorecidos);
        this.carregando.set(false);
      },
      error: (error) => {
        console.error('Erro ao carregar rankings:', error);
        this.erro.set(true);
        this.carregando.set(false);
      },
    });
  }
}
