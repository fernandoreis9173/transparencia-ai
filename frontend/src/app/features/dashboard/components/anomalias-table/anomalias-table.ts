import { CommonModule } from '@angular/common';
import { Component, DestroyRef, Input, OnChanges, OnInit, SimpleChanges, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { EMPTY, Subject, catchError, switchMap, tap } from 'rxjs';
import { ButtonModule } from 'primeng/button';
import { TableModule } from 'primeng/table';
import type { TableLazyLoadEvent } from 'primeng/types/table';

import {
  Anomalia,
  AnalyticsService,
  FiltrosAnalytics,
} from '../../../../core/services/analytics.service';

interface PedidoPagina {
  limit: number;
  offset: number;
}

/**
 * Anomalias (liquidado > empenhado) com paginação feita no servidor:
 * cada troca de página chama /anomalias?limit=..&offset=..
 */
@Component({
  selector: 'app-anomalias-table',
  standalone: true,
  imports: [CommonModule, TableModule, ButtonModule],
  templateUrl: './anomalias-table.html',
  styleUrl: './anomalias-table.scss',
})
export class AnomaliasTable implements OnInit, OnChanges {
  private readonly analytics = inject(AnalyticsService);
  private readonly pedidos$ = new Subject<PedidoPagina>();

  @Input() filtros: FiltrosAnalytics = {};

  itens = signal<Anomalia[]>([]);
  total = signal(0);
  primeiro = signal(0);
  linhas = signal(50);
  carregando = signal(false);
  erro = signal(false);

  constructor() {
    this.pedidos$
      .pipe(
        tap(() => {
          this.carregando.set(true);
          this.erro.set(false);
        }),
        // switchMap cancela a requisição anterior se o usuário trocar de página rápido.
        switchMap(({ limit, offset }) =>
          this.analytics.getAnomalias(limit, offset, this.filtros).pipe(
            catchError((error) => {
              console.error('Erro ao carregar anomalias:', error);
              this.erro.set(true);
              this.carregando.set(false);
              return EMPTY;
            }),
          ),
        ),
        takeUntilDestroyed(inject(DestroyRef)),
      )
      .subscribe((pagina) => {
        this.itens.set(pagina.items);
        this.total.set(pagina.total);
        this.carregando.set(false);
      });
  }

  ngOnInit(): void {
    this.carregarPagina();
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['filtros'] && !changes['filtros'].firstChange) {
      // Novos filtros: volta para a primeira página.
      this.primeiro.set(0);
      this.carregarPagina();
    }
  }

  aoMudarPagina(evento: TableLazyLoadEvent): void {
    this.primeiro.set(evento.first ?? 0);
    this.linhas.set(evento.rows ?? this.linhas());
    this.carregarPagina();
  }

  carregarPagina(): void {
    this.pedidos$.next({ limit: this.linhas(), offset: this.primeiro() });
  }
}
