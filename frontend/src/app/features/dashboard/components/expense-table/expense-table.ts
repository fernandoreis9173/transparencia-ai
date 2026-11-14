import { CommonModule } from '@angular/common';
import { Component, Input, OnChanges, OnInit, SimpleChanges, inject, signal } from '@angular/core';
import { finalize, Subscription } from 'rxjs';
import { ButtonModule } from 'primeng/button';
import { IconFieldModule } from 'primeng/iconfield';
import { InputIconModule } from 'primeng/inputicon';
import { InputTextModule } from 'primeng/inputtext';
import { TableModule } from 'primeng/table';

import {
  AnalyticsService,
  Empenho,
  FiltrosAnalytics,
  LIMITE_MAXIMO_API,
} from '../../../../core/services/analytics.service';

@Component({
  selector: 'app-expense-table',
  standalone: true,
  imports: [CommonModule, TableModule, ButtonModule, IconFieldModule, InputIconModule, InputTextModule],
  templateUrl: './expense-table.html',
  styleUrl: './expense-table.scss',
})
export class ExpenseTable implements OnInit, OnChanges {
  private readonly analytics = inject(AnalyticsService);
  private requisicao?: Subscription;

  /** O backend devolve no máximo 100 maiores empenhos; a página é local. */
  readonly limiteApi = LIMITE_MAXIMO_API;

  empenhos = signal<Empenho[]>([]);
  carregando = signal(true);
  erro = signal(false);

  @Input() filtros: FiltrosAnalytics = {};

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['filtros'] && !changes['filtros'].firstChange) {
      this.carregarEmpenhos();
    }
  }

  ngOnInit(): void {
    this.carregarEmpenhos();
  }

  carregarEmpenhos(): void {
    this.requisicao?.unsubscribe();
    this.carregando.set(true);
    this.erro.set(false);

    this.requisicao = this.analytics
      .getMaioresEmpenhos(this.limiteApi, this.filtros)
      .pipe(finalize(() => this.carregando.set(false)))
      .subscribe({
        next: (dados) => this.empenhos.set(dados),
        error: (error) => {
          console.error('Erro ao carregar empenhos:', error);
          this.erro.set(true);
        },
      });
  }
}
