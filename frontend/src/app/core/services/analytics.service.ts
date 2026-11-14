import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';

import { API_BASE_URL } from '../api.config';

export type SituacaoPagamento = 'NAO_PAGO' | 'PAGAMENTO_PARCIAL' | 'PAGO';

export interface ResumoFinanceiro {
  quantidade_empenhos: number;
  quantidade_exercicios: number;
  total_empenhado: number;
  total_liquidado: number;
  total_pago: number;
  total_pago_restos_a_pagar: number;
  quantidade_nao_pago: number;
  quantidade_pagamento_parcial: number;
  quantidade_pago: number;
  quantidade_anomalias: number;
}

export interface Contagens {
  quantidade_registros: number;
  quantidade_empenhos: number;
  quantidade_unidades: number;
  quantidade_orgaos: number;
}

export interface Empenho {
  ano_exercicio: number;
  num_empenho: string;
  data_registro_empenho: string;
  nome_orgao: string;
  nome_uo: string;
  nome_favorecido: string;
  vl_empenhado: number;
  vl_liquidado: number;
  vl_pago: number;
  liquidado_maior_que_empenhado: boolean;
}

interface Totais {
  quantidade_empenhos: number;
  total_empenhado: number;
  total_liquidado: number;
  total_pago: number;
}

export interface DespesaOrgao extends Totais {
  ano_exercicio: number;
  cod_orgao: string;
  nome_orgao: string;
}

export interface DespesaUnidade extends Totais {
  ano_exercicio: number;
  cod_uo: string;
  nome_uo: string;
}

export interface DespesaFavorecido extends Totais {
  ano_exercicio: number;
  cpf_cnpj_favorecido: string;
  nome_favorecido: string;
}

export interface EvolucaoMensal extends Totais {
  ano_exercicio: number;
  mes: string; // AAAA-MM-DD (primeiro dia do mês)
}

export interface SituacaoPagamentoResumo extends Totais {
  situacao_pagamento: SituacaoPagamento;
}

/** Item de /anomalias. */
export interface Anomalia {
  ano_exercicio: number;
  num_empenho: string;
  data_registro_empenho: string | null;
  nome_orgao: string;
  nome_uo: string;
  cpf_cnpj_favorecido: string;
  nome_favorecido: string;
  vl_empenhado: number;
  vl_liquidado: number;
  vl_pago: number;
  diferenca_liquidado_empenhado: number;
  percentual_liquidado: number | null;
  liquidado_maior_que_empenhado: boolean;
}

/** Envelope das respostas paginadas pelo servidor. */
export interface Paginado<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
}

export interface FiltrosAnalytics {
  ano_exercicio?: number | null;
  cod_uo?: string | null;
  nome_favorecido?: string | null;
  situacao_pagamento?: SituacaoPagamento | null;
  apenas_anomalias?: boolean | null;
}

/** Limite máximo aceito pelo backend (limit/limite). */
export const LIMITE_MAXIMO_API = 100;

@Injectable({
  providedIn: 'root',
})
export class AnalyticsService {
  private readonly http = inject(HttpClient);

  private readonly apiUrl = `${API_BASE_URL}/api/analytics`;

  private montarParametros(filtros: FiltrosAnalytics = {}): HttpParams {
    let params = new HttpParams();

    if (filtros.ano_exercicio != null) {
      params = params.set('ano_exercicio', filtros.ano_exercicio);
    }

    if (filtros.cod_uo?.trim()) {
      params = params.set('cod_uo', filtros.cod_uo.trim());
    }

    if (filtros.nome_favorecido?.trim()) {
      params = params.set('nome_favorecido', filtros.nome_favorecido.trim());
    }

    if (filtros.situacao_pagamento) {
      params = params.set('situacao_pagamento', filtros.situacao_pagamento);
    }

    // false/null significam "sem restrição": o parâmetro só é enviado
    // quando o usuário pede apenas as anomalias.
    if (filtros.apenas_anomalias === true) {
      params = params.set('apenas_anomalias', true);
    }

    return params;
  }

  getResumo(filtros: FiltrosAnalytics = {}): Observable<ResumoFinanceiro> {
    return this.http.get<ResumoFinanceiro>(`${this.apiUrl}/resumo`, {
      params: this.montarParametros(filtros),
    });
  }

  /** Quantidades distintas da base filtrada (a consulta sem filtros leva alguns segundos). */
  getContagens(filtros: FiltrosAnalytics = {}): Observable<Contagens> {
    return this.http.get<Contagens>(`${this.apiUrl}/contagens`, {
      params: this.montarParametros(filtros),
    });
  }

  getOrgaos(filtros: FiltrosAnalytics = {}): Observable<DespesaOrgao[]> {
    return this.http.get<DespesaOrgao[]>(`${this.apiUrl}/orgaos`, {
      params: this.montarParametros(filtros),
    });
  }

  getUnidades(filtros: FiltrosAnalytics = {}): Observable<DespesaUnidade[]> {
    return this.http.get<DespesaUnidade[]>(`${this.apiUrl}/unidades`, {
      params: this.montarParametros(filtros),
    });
  }

  /** Ranking de favorecidos. O backend aceita `limite` de 1 a 100. */
  getFavorecidos(limite = 10, filtros: FiltrosAnalytics = {}): Observable<DespesaFavorecido[]> {
    const params = this.montarParametros(filtros).set('limite', limite);
    return this.http.get<DespesaFavorecido[]>(`${this.apiUrl}/favorecidos`, { params });
  }

  getEvolucaoMensal(filtros: FiltrosAnalytics = {}): Observable<EvolucaoMensal[]> {
    return this.http.get<EvolucaoMensal[]>(`${this.apiUrl}/evolucao-mensal`, {
      params: this.montarParametros(filtros),
    });
  }

  getSituacaoPagamento(filtros: FiltrosAnalytics = {}): Observable<SituacaoPagamentoResumo[]> {
    return this.http.get<SituacaoPagamentoResumo[]>(`${this.apiUrl}/situacao-pagamento`, {
      params: this.montarParametros(filtros),
    });
  }

  /** Anomalias paginadas no servidor (limit 1–100, offset ≥ 0). */
  getAnomalias(
    limit = 50,
    offset = 0,
    filtros: FiltrosAnalytics = {},
  ): Observable<Paginado<Anomalia>> {
    const params = this.montarParametros(filtros).set('limit', limit).set('offset', offset);
    return this.http.get<Paginado<Anomalia>>(`${this.apiUrl}/anomalias`, { params });
  }

  /** Maiores empenhos. O backend aceita `limite` de 1 a 100. */
  getMaioresEmpenhos(limite = 20, filtros: FiltrosAnalytics = {}): Observable<Empenho[]> {
    const params = this.montarParametros(filtros).set('limite', limite);
    return this.http.get<Empenho[]>(`${this.apiUrl}/maiores-empenhos`, { params });
  }
}
