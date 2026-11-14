import { Injectable } from '@angular/core';

type TipoColuna = 'texto' | 'data' | 'moeda' | 'situacao';

interface Coluna {
  campo: string;
  rotulo: string;
  tipo: TipoColuna;
  largura: number;
}

export interface DadosRelatorio {
  titulo: string;
  /** Linhas descritivas abaixo do título (pergunta, intervalo exibido, filtros). */
  descricao: string[];
  linhas: Record<string, unknown>[];
  /** Observações exibidas ao final (por exemplo, o aviso sobre anomalias). */
  observacoes?: string[];
}

export type FormatoRelatorio = 'pdf' | 'xlsx';

const COLUNAS: Coluna[] = [
  { campo: 'num_empenho', rotulo: 'Empenho', tipo: 'texto', largura: 15 },
  { campo: 'data_registro_empenho', rotulo: 'Data', tipo: 'data', largura: 12 },
  { campo: 'nome_orgao', rotulo: 'Órgão', tipo: 'texto', largura: 30 },
  { campo: 'nome_uo', rotulo: 'Unidade orçamentária', tipo: 'texto', largura: 32 },
  { campo: 'nome_favorecido', rotulo: 'Favorecido', tipo: 'texto', largura: 36 },
  { campo: 'situacao_pagamento', rotulo: 'Situação', tipo: 'situacao', largura: 18 },
  { campo: 'vl_empenhado', rotulo: 'Empenhado', tipo: 'moeda', largura: 18 },
  { campo: 'vl_liquidado', rotulo: 'Liquidado', tipo: 'moeda', largura: 18 },
  { campo: 'vl_pago', rotulo: 'Pago', tipo: 'moeda', largura: 18 },
  { campo: 'diferenca_liquidado_empenhado', rotulo: 'Diferença (liquidado - empenhado)', tipo: 'moeda', largura: 24 },
];

const SITUACOES: Record<string, string> = {
  NAO_PAGO: 'Não pago',
  PAGAMENTO_PARCIAL: 'Pagamento parcial',
  PAGO: 'Pago',
};

const brl = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });

function numero(valor: unknown): number | null {
  if (valor === null || valor === undefined || valor === '') {
    return null;
  }

  const n = Number(valor);
  return Number.isFinite(n) ? n : null;
}

function data(valor: unknown): Date | null {
  if (!valor) {
    return null;
  }

  const d = new Date(String(valor));
  return Number.isNaN(d.getTime()) ? null : d;
}

/** Gera relatórios (PDF ou Excel) a partir das linhas exibidas em uma tabela do chat. */
@Injectable({ providedIn: 'root' })
export class ExportRelatorioService {
  /** Colunas que existem em pelo menos uma linha, na ordem de leitura. */
  colunasDisponiveis(linhas: Record<string, unknown>[]): Coluna[] {
    return COLUNAS.filter((c) => linhas.some((l) => l[c.campo] !== null && l[c.campo] !== undefined));
  }

  async baixar(formato: FormatoRelatorio, relatorio: DadosRelatorio): Promise<void> {
    if (!relatorio.linhas.length) {
      throw new Error('Não há registros para exportar.');
    }

    if (formato === 'pdf') {
      await this.gerarPdf(relatorio);
    } else {
      await this.gerarExcel(relatorio);
    }
  }

  private textoCelula(coluna: Coluna, valor: unknown): string {
    switch (coluna.tipo) {
      case 'moeda': {
        const n = numero(valor);
        return n === null ? '' : brl.format(n);
      }
      case 'data': {
        const d = data(valor);
        return d ? d.toLocaleDateString('pt-BR') : '';
      }
      case 'situacao':
        return valor ? (SITUACOES[String(valor)] ?? String(valor)) : '';
      default:
        return valor === null || valor === undefined ? '' : String(valor);
    }
  }

  private nomeArquivo(titulo: string, extensao: string): string {
    const slug = titulo
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '');

    const agora = new Date();
    const dois = (n: number) => String(n).padStart(2, '0');
    const carimbo = `${agora.getFullYear()}${dois(agora.getMonth() + 1)}${dois(agora.getDate())}-${dois(agora.getHours())}${dois(agora.getMinutes())}`;

    return `relatorio-${slug || 'consulta'}-${carimbo}.${extensao}`;
  }

  private salvar(blob: Blob, nome: string): void {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = nome;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  private async gerarExcel(relatorio: DadosRelatorio): Promise<void> {
    // Carregado sob demanda: a biblioteca só entra no navegador ao baixar.
    const { Workbook } = await import('exceljs');
    const colunas = this.colunasDisponiveis(relatorio.linhas);

    const livro = new Workbook();
    livro.creator = 'Transparência AI';
    livro.created = new Date();

    const planilha = livro.addWorksheet('Relatório', {
      views: [{ state: 'frozen', ySplit: 3 + relatorio.descricao.length }],
    });

    const ultima = colunas.length;
    const linhaTitulo = planilha.addRow([relatorio.titulo]);
    planilha.mergeCells(1, 1, 1, ultima);
    linhaTitulo.font = { bold: true, size: 14 };

    for (const texto of relatorio.descricao) {
      const l = planilha.addRow([texto]);
      planilha.mergeCells(l.number, 1, l.number, ultima);
      l.font = { color: { argb: 'FF475467' } };
    }

    const gerado = planilha.addRow([`Gerado em ${new Date().toLocaleString('pt-BR')}`]);
    planilha.mergeCells(gerado.number, 1, gerado.number, ultima);
    gerado.font = { italic: true, color: { argb: 'FF667085' } };

    const cabecalho = planilha.addRow(colunas.map((c) => c.rotulo));
    cabecalho.font = { bold: true, color: { argb: 'FFFFFFFF' } };
    cabecalho.eachCell((celula) => {
      celula.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FF024AD8' } };
      celula.alignment = { vertical: 'middle', wrapText: true };
    });

    for (const linha of relatorio.linhas) {
      const nova = planilha.addRow(
        colunas.map((c) => {
          if (c.tipo === 'moeda') {
            return numero(linha[c.campo]);
          }

          if (c.tipo === 'data') {
            return data(linha[c.campo]);
          }

          return this.textoCelula(c, linha[c.campo]);
        }),
      );

      colunas.forEach((c, i) => {
        const celula = nova.getCell(i + 1);

        if (c.tipo === 'moeda') {
          celula.numFmt = '"R$" #,##0.00;[Red]-"R$" #,##0.00';
        } else if (c.tipo === 'data') {
          celula.numFmt = 'dd/mm/yyyy';
        }
      });
    }

    colunas.forEach((c, i) => (planilha.getColumn(i + 1).width = c.largura));
    planilha.autoFilter = {
      from: { row: cabecalho.number, column: 1 },
      to: { row: cabecalho.number, column: ultima },
    };

    if (relatorio.observacoes?.length) {
      planilha.addRow([]);

      for (const obs of relatorio.observacoes) {
        const l = planilha.addRow([obs]);
        planilha.mergeCells(l.number, 1, l.number, ultima);
        l.font = { italic: true, color: { argb: 'FF92400E' } };
        l.alignment = { wrapText: true, vertical: 'top' };
        l.height = 30;
      }
    }

    const buffer = await livro.xlsx.writeBuffer();

    this.salvar(
      new Blob([buffer], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      }),
      this.nomeArquivo(relatorio.titulo, 'xlsx'),
    );
  }

  private async gerarPdf(relatorio: DadosRelatorio): Promise<void> {
    const [{ jsPDF }, { default: autoTable }] = await Promise.all([
      import('jspdf'),
      import('jspdf-autotable'),
    ]);

    const colunas = this.colunasDisponiveis(relatorio.linhas);
    const doc = new jsPDF({ orientation: 'landscape', unit: 'pt', format: 'a4' });
    const margem = 36;
    const larguraUtil = doc.internal.pageSize.getWidth() - margem * 2;

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(16);
    doc.setTextColor(23, 43, 77);
    doc.text(relatorio.titulo, margem, 44);

    doc.setFont('helvetica', 'normal');
    doc.setFontSize(9);
    doc.setTextColor(71, 84, 103);

    let y = 62;

    for (const texto of relatorio.descricao) {
      for (const linha of doc.splitTextToSize(texto, larguraUtil) as string[]) {
        doc.text(linha, margem, y);
        y += 12;
      }
    }

    doc.setTextColor(102, 112, 133);
    doc.text(`Gerado em ${new Date().toLocaleString('pt-BR')}`, margem, y);
    y += 10;

    autoTable(doc, {
      startY: y + 6,
      margin: { left: margem, right: margem, bottom: 40 },
      head: [colunas.map((c) => c.rotulo)],
      body: relatorio.linhas.map((l) => colunas.map((c) => this.textoCelula(c, l[c.campo]))),
      styles: { fontSize: 7.5, cellPadding: 3, overflow: 'linebreak' },
      headStyles: { fillColor: [2, 74, 216], textColor: 255, fontStyle: 'bold' },
      alternateRowStyles: { fillColor: [247, 249, 252] },
      columnStyles: Object.fromEntries(
        colunas.map((c, i) => [i, c.tipo === 'moeda' ? { halign: 'right', cellWidth: 70 } : {}]),
      ),
      didDrawPage: () => {
        const pagina = doc.getNumberOfPages();
        doc.setFontSize(8);
        doc.setTextColor(102, 112, 133);
        doc.text(
          `Transparência AI · página ${pagina}`,
          margem,
          doc.internal.pageSize.getHeight() - 20,
        );
      },
    });

    if (relatorio.observacoes?.length) {
      const fim = (doc as unknown as { lastAutoTable?: { finalY: number } }).lastAutoTable?.finalY ?? y;
      let yObs = fim + 18;

      doc.setFontSize(8.5);
      doc.setTextColor(146, 64, 14);

      for (const obs of relatorio.observacoes) {
        for (const linha of doc.splitTextToSize(obs, larguraUtil) as string[]) {
          if (yObs > doc.internal.pageSize.getHeight() - 40) {
            doc.addPage();
            yObs = 50;
          }

          doc.text(linha, margem, yObs);
          yObs += 11;
        }
      }
    }

    this.salvar(doc.output('blob'), this.nomeArquivo(relatorio.titulo, 'pdf'));
  }
}
