import { Pipe, PipeTransform } from '@angular/core';

/**
 * Converte o Markdown devolvido pela IA (negrito, itálico, listas, títulos,
 * código e links) em HTML. O texto é escapado antes da conversão, então
 * nenhum HTML vindo da resposta é interpretado; o resultado ainda passa
 * pelo sanitizador do Angular ao ser usado em [innerHTML].
 */
@Pipe({ name: 'markdown', standalone: true })
export class MarkdownPipe implements PipeTransform {
  transform(valor: string | null | undefined): string {
    return valor ? converterMarkdown(valor) : '';
  }
}

interface Lista {
  tipo: 'ul' | 'ol';
  recuo: number;
}

export function converterMarkdown(texto: string): string {
  const linhas = escaparHtml(texto.replace(/\r\n?/g, '\n')).split('\n');
  const saida: string[] = [];
  const listas: Lista[] = [];
  let paragrafo: string[] = [];
  let itemAberto = false;

  const fecharParagrafo = () => {
    if (paragrafo.length) {
      saida.push(`<p>${paragrafo.map(formatarInline).join('<br>')}</p>`);
      paragrafo = [];
    }
  };

  const fecharListasAte = (recuo: number) => {
    while (listas.length && listas[listas.length - 1].recuo > recuo) {
      saida.push(`</li></${listas.pop()!.tipo}>`);
    }
  };

  const fecharTodasListas = () => {
    fecharListasAte(-1);
    itemAberto = false;
  };

  for (const linha of linhas) {
    const item = /^(\s*)([*+-]|\d+[.)])\s+(.*)$/.exec(linha);

    if (item) {
      fecharParagrafo();
      const recuo = item[1].replace(/\t/g, '    ').length;
      const tipo: Lista['tipo'] = /\d/.test(item[2]) ? 'ol' : 'ul';
      const atual = listas[listas.length - 1];

      if (!atual || recuo > atual.recuo) {
        listas.push({ tipo, recuo });
        saida.push(`<${tipo}>`);
      } else {
        fecharListasAte(recuo);
        const topo = listas[listas.length - 1];

        if (topo && topo.tipo !== tipo) {
          saida.push(`</li></${listas.pop()!.tipo}>`);
          listas.push({ tipo, recuo });
          saida.push(`<${tipo}>`);
        } else if (itemAberto) {
          saida.push('</li>');
        }
      }

      saida.push(`<li>${formatarInline(item[3])}`);
      itemAberto = true;
      continue;
    }

    if (!linha.trim()) {
      fecharParagrafo();
      continue;
    }

    // Linha recuada logo após um item continua o mesmo item.
    if (listas.length && /^\s+\S/.test(linha)) {
      saida.push(`<br>${formatarInline(linha.trim())}`);
      continue;
    }

    fecharTodasListas();

    const titulo = /^(#{1,6})\s+(.*?)\s*#*$/.exec(linha);
    if (titulo) {
      fecharParagrafo();
      // h1/h2 ficariam grandes demais no painel; usa h5/h6.
      const nivel = Math.min(titulo[1].length + 4, 6);
      saida.push(`<h${nivel}>${formatarInline(titulo[2])}</h${nivel}>`);
      continue;
    }

    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(linha)) {
      fecharParagrafo();
      saida.push('<hr>');
      continue;
    }

    paragrafo.push(linha.trim());
  }

  fecharParagrafo();
  fecharTodasListas();

  return saida.join('');
}

function formatarInline(texto: string): string {
  const codigos: string[] = [];

  return texto
    .replace(/`([^`]+)`/g, (_, codigo: string) => {
      codigos.push(`<code>${codigo}</code>`);
      return `\u0000${codigos.length - 1}\u0000`;
    })
    .replace(/\*\*(?=\S)([\s\S]*?\S)\*\*/g, '<strong>$1</strong>')
    .replace(/__(?=\S)([\s\S]*?\S)__/g, '<strong>$1</strong>')
    .replace(/(^|[^*\w])\*(?=\S)([^*]*?\S)\*(?!\*)/g, '$1<em>$2</em>')
    .replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>',
    )
    .replace(/\u0000(\d+)\u0000/g, (_, i: string) => codigos[Number(i)]);
}

function escaparHtml(texto: string): string {
  return texto
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
