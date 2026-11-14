import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { AnalyticsService } from './analytics.service';
import { API_BASE_URL } from '../api.config';

describe('AnalyticsService', () => {
  let service: AnalyticsService;
  let http: HttpTestingController;
  const base = `${API_BASE_URL}/api/analytics`;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    service = TestBed.inject(AnalyticsService);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('getAnomalias envia limit, offset e filtros e devolve o envelope paginado', () => {
    let resposta: unknown;
    service
      .getAnomalias(25, 50, { ano_exercicio: 2025, situacao_pagamento: 'PAGO', cod_uo: ' 123 ' })
      .subscribe((r) => (resposta = r));

    const req = http.expectOne((r) => r.url === `${base}/anomalias`);
    expect(req.request.params.get('limit')).toBe('25');
    expect(req.request.params.get('offset')).toBe('50');
    expect(req.request.params.get('ano_exercicio')).toBe('2025');
    expect(req.request.params.get('situacao_pagamento')).toBe('PAGO');
    expect(req.request.params.get('cod_uo')).toBe('123');

    const envelope = { items: [], total: 48810, limit: 25, offset: 50, has_next: true };
    req.flush(envelope);
    expect(resposta).toEqual(envelope);
  });

  it('usa limit=50 e offset=0 por padrão', () => {
    service.getAnomalias().subscribe();
    const req = http.expectOne((r) => r.url === `${base}/anomalias`);
    expect(req.request.params.get('limit')).toBe('50');
    expect(req.request.params.get('offset')).toBe('0');
    req.flush({ items: [], total: 0, limit: 50, offset: 0, has_next: false });
  });

  it('apenas_anomalias só é enviado quando true (false/null = sem restrição)', () => {
    for (const valor of [false, null, undefined]) {
      service.getResumo({ apenas_anomalias: valor }).subscribe();
      const req = http.expectOne((r) => r.url === `${base}/resumo`);
      expect(req.request.params.has('apenas_anomalias')).toBe(false);
      req.flush({});
    }

    service.getResumo({ apenas_anomalias: true }).subscribe();
    const req = http.expectOne((r) => r.url === `${base}/resumo`);
    expect(req.request.params.get('apenas_anomalias')).toBe('true');
    req.flush({});
  });

  it('rankings usam o parâmetro limite do backend', () => {
    service.getFavorecidos(100).subscribe();
    http.expectOne((r) => r.url === `${base}/favorecidos` && r.params.get('limite') === '100').flush([]);

    service.getMaioresEmpenhos(100, { ano_exercicio: 2025 }).subscribe();
    const req = http.expectOne((r) => r.url === `${base}/maiores-empenhos`);
    expect(req.request.params.get('limite')).toBe('100');
    expect(req.request.params.get('ano_exercicio')).toBe('2025');
    req.flush([]);
  });

  it('chama os demais endpoints agregados sem limite', () => {
    service.getOrgaos().subscribe();
    service.getUnidades().subscribe();
    service.getEvolucaoMensal().subscribe();
    service.getSituacaoPagamento().subscribe();

    for (const caminho of ['orgaos', 'unidades', 'evolucao-mensal', 'situacao-pagamento']) {
      const req = http.expectOne((r) => r.url === `${base}/${caminho}`);
      expect(req.request.params.has('limite')).toBe(false);
      req.flush([]);
    }
  });
});
