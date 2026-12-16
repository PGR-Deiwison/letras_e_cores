// Documentos da escola (ficha individual, histórico escolar, boletim e declarações).
// Todos saem com a logo e os dados da escola, preenchidos com o que os professores lançaram.
// Uso: documento.html?tipo=ficha|historico|boletim|declaracao&aluno=ID[&ano=AAAA][&modelo=matricula]

const Documentos = (() => {
    const API = window.location.origin + '/api';
    const MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto',
        'setembro', 'outubro', 'novembro', 'dezembro'];
    const RESULTADOS = {
        aprovado: 'Aprovado(a)', reprovado: 'Reprovado(a)', transferido: 'Transferido(a)',
        desistente: 'Desistente', concluido: 'Concluído', em_andamento: 'Em andamento',
        pendente: 'Pendente', cursando: 'Cursando'
    };
    const PARENTESCOS = { mae: 'Mãe', pai: 'Pai', avo: 'Avó/Avô', tio: 'Tia/Tio', responsavel_legal: 'Responsável legal', outro: 'Responsável' };
    const TURNOS = { manha: 'Manhã', tarde: 'Tarde', integral: 'Integral' };

    // ===== utilitários =====
    const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const nota = v => (v === null || v === undefined || v === '') ? '–' : Number(v).toFixed(1).replace('.', ',');
    const pct = v => (v === null || v === undefined) ? '–' : `${String(v).replace('.', ',')}%`;
    const data = iso => iso ? String(iso).slice(0, 10).split('-').reverse().join('/') : '–';
    const resultado = r => RESULTADOS[r] || (r ? r.charAt(0).toUpperCase() + r.slice(1) : '–');
    const dataExtenso = (d = new Date()) => `${d.getDate()} de ${MESES[d.getMonth()]} de ${d.getFullYear()}`;

    async function api(caminho) {
        const token = localStorage.getItem('access_token');
        const resposta = await fetch(API + caminho, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
        const corpo = await resposta.json().catch(() => ({}));
        if (resposta.status === 401) throw new Error('Sua sessão expirou. Faça login novamente.');
        if (!resposta.ok) throw new Error(corpo.erro || 'Não foi possível carregar o documento.');
        return corpo;
    }

    let escolaCache = null;
    async function escola() {
        if (!escolaCache) escolaCache = await api('/escola');
        return escolaCache;
    }

    // ===== partes comuns =====
    // oficial = true: modelo da escola, com o brasão do estado à esquerda e a logo à direita
    function cabecalho(e, titulo, subtitulo = '', oficial = false) {
        const linha1 = [e.endereco, e.cidade_uf, e.cep && `CEP ${e.cep}`].filter(Boolean).join(' – ');
        const linha2 = [e.telefone && `Tel.: ${e.telefone}`, e.email].filter(Boolean).join(' · ');
        const linha3 = [e.cnpj && `CNPJ: ${e.cnpj}`, e.inep && `INEP: ${e.inep}`, e.autorizacao].filter(Boolean).join(' · ');
        return `
            <header class="doc-cabecalho${oficial && e.brasao ? ' doc-cabecalho-oficial' : ''}">
                ${oficial && e.brasao ? `<img class="doc-brasao" src="${esc(e.brasao)}" alt="Brasão do Estado">` : ''}
                <img class="doc-logo" src="${esc(e.logo)}" alt="Logo ${esc(e.nome)}">
                <div class="doc-cabecalho-texto">
                    <div class="doc-escola-nome">${esc(e.nome)}</div>
                    ${e.subtitulo ? `<div class="doc-escola-sub">${esc(e.subtitulo)}</div>` : ''}
                    <div class="doc-escola-dados">${[linha1, linha2, linha3].filter(Boolean).map(esc).join('<br>')}</div>
                </div>
            </header>
            <h2 class="doc-titulo">${esc(titulo)}</h2>
            ${subtitulo ? `<p class="doc-subtitulo">${esc(subtitulo)}</p>` : ''}`;
    }

    function rodape(e, assinaturas = ['Secretário(a) Escolar', 'Diretor(a)']) {
        return `
            <p class="doc-local-data">${esc(e.cidade_uf || '')}${e.cidade_uf ? ', ' : ''}${dataExtenso()}.</p>
            <div class="doc-assinaturas">${assinaturas.map(a => `<div>${esc(a)}</div>`).join('')}</div>
            <p class="doc-emissao">Documento emitido pelo sistema escolar em ${new Date().toLocaleString('pt-BR')}.</p>`;
    }

    function filiacao(responsaveis) {
        return (responsaveis || []).map(r => `${esc(r.nome)}${r.parentesco ? ` (${esc(PARENTESCOS[r.parentesco] || r.parentesco)})` : ''}`).join('; ') || '–';
    }

    function campo(rotulo, valor) {
        return `<div><span>${esc(rotulo)}</span>${valor || '–'}</div>`;
    }

    // Média parcial de um ano em andamento (média das médias das disciplinas com nota lançada)
    function mediaParcial(h) {
        const media = vs => { const v = vs.filter(x => x !== null && x !== undefined); return v.length ? v.reduce((s, x) => s + x, 0) / v.length : null; };
        return media((h.disciplinas || []).map(d => d.media_final ?? media([d.b1, d.b2, d.b3, d.b4])));
    }

    const classeNota = (v, media) => (v !== null && v !== undefined && v < media) ? 'doc-baixa' : '';

    // ===== FICHA INDIVIDUAL =====
    async function ficha(alunoId, ano) {
        const r = await api(`/alunos/${alunoId}/ficha${ano ? `?ano=${ano}` : ''}`);
        const { escola: e, aluno: a, ficha: f } = r;
        const media = f.media_aprovacao;
        const turma = f.matricula;

        const linhas = f.disciplinas.map(d => `
            <tr>
                <td>${esc(d.disciplina)}${d.professores.length ? `<span class="doc-det">${esc(d.professores.join(', '))}</span>` : ''}</td>
                ${d.bimestres.map(b => `<td class="${classeNota(b.nota, media)}">${nota(b.nota)}${
                    (b.avm !== null || b.avb !== null || b.rec !== null)
                        ? `<span class="doc-det">AVM ${nota(b.avm)} · AVB ${nota(b.avb)}${b.rec !== null ? ` · REC ${nota(b.rec)}` : ''}</span>` : ''}</td>`).join('')}
                <td class="${classeNota(d.media_final ?? d.media_parcial, media)}"><strong>${nota(d.media_final ?? d.media_parcial)}</strong>${d.media_final === null && d.media_parcial !== null ? '<span class="doc-det">parcial</span>' : ''}</td>
                <td class="${d.situacao === 'reprovado' ? 'doc-baixa' : d.situacao === 'aprovado' ? 'doc-ok' : ''}">${resultado(d.situacao)}</td>
            </tr>`).join('') || '<tr><td colspan="7">Nenhuma nota lançada ainda neste ano letivo.</td></tr>';

        const freq = f.frequencia.map(b => `
            <tr><td>${b.bimestre}º bimestre</td><td>${b.dias_letivos}</td><td>${b.presencas}</td>
                <td class="${b.faltas ? 'doc-baixa' : ''}">${b.faltas}</td><td>${pct(b.percentual)}</td></tr>`).join('');
        const ft = f.frequencia_total;

        const historico = f.historico.map(h => `
            <tr><td>${h.ano}</td><td>${esc(h.serie_nome)}</td><td>${esc(h.escola || e.nome)}</td>
                <td>${nota(h.media_geral)}</td><td>${pct(h.frequencia_percentual)}</td><td>${resultado(h.resultado)}</td></tr>`).join('');

        const obs = f.observacoes.length ? `<ul class="doc-lista">${f.observacoes.map(o =>
            `<li><strong>${esc(o.disciplina)} – ${o.bimestre}º bim.:</strong> ${esc(o.texto)}</li>`).join('')}</ul>` : '<p>Sem observações registradas.</p>';
        // Ano em andamento: notas que ainda faltam não são pendência, só aparecem depois do encerramento
        const avisos = [...f.motivos, ...(f.ano_status === 'encerrado' ? f.pendencias : [])];
        const pend = avisos.length ? `<ul class="doc-lista">${avisos.map(p => `<li>${esc(p)}</li>`).join('')}</ul>` : '';

        return {
            anos: f.anos_disponiveis, ano: f.ano,
            html: `
            ${cabecalho(e, 'Ficha Individual do Aluno', `Ano letivo ${f.ano}`)}
            <section class="doc-secao">
                <h3>Identificação</h3>
                <div class="doc-dados">
                    ${campo('Aluno(a)', `<strong>${esc(a.nome)}</strong>`)}
                    ${campo('Matrícula', esc(a.matricula))}
                    ${campo('Data de nascimento', data(a.data_nascimento))}
                    ${campo('Turma', esc(turma.serie_nome))}
                    ${campo('Nível', esc(turma.nivel_nome))}
                    ${campo('Turno', esc(TURNOS[turma.turno] || turma.turno))}
                    ${campo('Situação da matrícula', resultado(turma.status))}
                    ${a.cpf !== undefined ? campo('CPF', esc(a.cpf)) : ''}
                    ${campo('Filiação / responsáveis', filiacao(a.responsaveis))}
                </div>
            </section>
            <section class="doc-secao">
                <h3>Rendimento por disciplina</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Disciplina</th><th>1º Bim</th><th>2º Bim</th><th>3º Bim</th><th>4º Bim</th><th>Média</th><th>Situação</th></tr></thead>
                    <tbody>${linhas}</tbody>
                </table></div>
                <p style="font-size:.8em;color:#666;margin:4px 0 0">Média para aprovação: ${nota(media)}. Notas em vermelho estão abaixo da média.</p>
            </section>
            <section class="doc-secao">
                <h3>Frequência</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Período</th><th>Dias letivos</th><th>Presenças</th><th>Faltas</th><th>Frequência</th></tr></thead>
                    <tbody>${freq}</tbody>
                    <tfoot><tr><td>Total do ano</td><td>${ft.dias_letivos}</td><td>${ft.dias_letivos - ft.faltas}</td><td>${ft.faltas}</td><td>${pct(ft.percentual)}</td></tr></tfoot>
                </table></div>
            </section>
            <section class="doc-secao">
                <h3>Desempenho geral</h3>
                <div class="doc-resultado">
                    <div><span>Média geral${f.media_geral === null && f.media_geral_parcial !== null ? ' (parcial)' : ''}</span><strong>${nota(f.media_geral ?? f.media_geral_parcial)}</strong></div>
                    <div><span>Frequência</span><strong class="${ft.percentual !== null && ft.percentual < f.frequencia_minima ? 'doc-baixa' : ''}">${pct(ft.percentual)}</strong></div>
                    <div><span>Total de faltas</span><strong>${ft.faltas}</strong></div>
                    <div><span>Resultado</span><strong>${resultado(f.resultado)}</strong></div>
                </div>
                ${pend}
            </section>
            <section class="doc-secao"><h3>Observações dos professores</h3>${obs}</section>
            <section class="doc-secao">
                <h3>Histórico escolar</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Ano</th><th>Série/Ano</th><th>Escola</th><th>Média</th><th>Frequência</th><th>Resultado</th></tr></thead>
                    <tbody>${historico || '<tr><td colspan="6">Sem registros.</td></tr>'}</tbody>
                </table></div>
            </section>
            ${rodape(e, ['Professor(a) / Coordenação', 'Secretário(a) Escolar', 'Diretor(a)'])}`
        };
    }

    // ===== HISTÓRICO ESCOLAR (modelo oficial da escola: certificado + quadro do 1º ao 5º ano) =====
    const SERIES_FUNDAMENTAL = [1, 2, 3, 4, 5];
    const DISCIPLINAS_OFICIAIS = ['Língua Portuguesa', 'Matemática', 'Ciências', 'História', 'Geografia', 'Artes',
        'Ética e Cidadania', 'L.E.M. Inglês', 'Educação Física'];
    const ALIAS_DISCIPLINAS = {
        portugues: 'Língua Portuguesa', linguaportuguesa: 'Língua Portuguesa', matematica: 'Matemática',
        ciencias: 'Ciências', ciencia: 'Ciências', historia: 'História', geografia: 'Geografia', arte: 'Artes',
        artes: 'Artes', eticaecidadania: 'Ética e Cidadania', ingles: 'L.E.M. Inglês', lemingles: 'L.E.M. Inglês',
        linguainglesa: 'L.E.M. Inglês', educacaofisica: 'Educação Física', edfisica: 'Educação Física'
    };
    const ESTADOS = { AC: 'Acre', AL: 'Alagoas', AP: 'Amapá', AM: 'Amazonas', BA: 'Bahia', CE: 'Ceará', DF: 'Distrito Federal',
        ES: 'Espírito Santo', GO: 'Goiás', MA: 'Maranhão', MT: 'Mato Grosso', MS: 'Mato Grosso do Sul', MG: 'Minas Gerais',
        PA: 'Pará', PB: 'Paraíba', PR: 'Paraná', PE: 'Pernambuco', PI: 'Piauí', RJ: 'Rio de Janeiro', RN: 'Rio Grande do Norte',
        RS: 'Rio Grande do Sul', RO: 'Rondônia', RR: 'Roraima', SC: 'Santa Catarina', SP: 'São Paulo', SE: 'Sergipe', TO: 'Tocantins' };
    const CRITERIO_APURACAO = [
        '1º, 2º e 4º ano: sem atribuição de notas, avaliação formativa periódica com Parecer Descritivo Individual, Ficha Individual de avaliação sobre desenvolvimento afetivo e cognitivo sendo aprovado em Progressão Continuada (APC). Em consonância à LDB 9.394/96, Resolução CEB/CEE/AL Nº 08/2007 e Portaria Nº 22/2008.',
        '3º e 5º ano: com avaliação formativa e somativa, Parecer Descritivo Individual, Ficha Individual de Avaliação sobre o desenvolvimento sócio afetivo e cognitivo com aprovação através de Média Global Final: mínimo 6,0 (seis).',
        'Frequência igual ou superior a 75% da carga horária anual para aprovação.'
    ];

    const chaveTexto = t => String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z]/g, '');
    const nomeOficial = nome => ALIAS_DISCIPLINAS[chaveTexto(nome)] || nome;
    const serieNumero = nome => { const m = String(nome || '').match(/([1-9])\s*[ºª°o]?\s*ano/i); return m ? Number(m[1]) : null; };
    const dataLonga = iso => { if (!iso) return null; const [a, m, d] = String(iso).slice(0, 10).split('-').map(Number); return `${d} de ${MESES[m - 1]} de ${a}`; };

    function separarCidadeUf(texto) {
        const partes = String(texto || '').split(/\s*[\/-]\s*/).filter(Boolean);
        const uf = partes.length > 1 && /^[A-Za-z]{2}$/.test(partes[partes.length - 1]) ? partes.pop().toUpperCase() : '';
        return { cidade: partes.join(' - '), uf };
    }

    async function historico(alunoId) {
        const [r, e] = await Promise.all([api(`/alunos/${alunoId}/historico`), escola()]);
        const a = r.aluno;
        const anos = r.anos || [];

        // Um registro por série (1º ao 5º ano); se o aluno repetiu, vale o ano mais recente
        const porSerie = {};
        anos.forEach(h => { const n = serieNumero(h.serie_nome); if (SERIES_FUNDAMENTAL.includes(n)) porSerie[n] = h; });
        const semNotas = h => !(h.disciplinas || []).some(d => [d.b1, d.b2, d.b3, d.b4, d.media_final].some(v => v !== null && v !== undefined));
        const palavraVertical = h => {
            if (['transferido', 'desistente'].includes(h.resultado)) return h.resultado.toUpperCase();
            if (h.resultado === 'aprovado' && semNotas(h)) return 'APC';
            return null;
        };

        // Disciplinas: a lista oficial e qualquer outra lançada no sistema
        const disciplinas = [...DISCIPLINAS_OFICIAIS];
        Object.values(porSerie).forEach(h => (h.disciplinas || []).forEach(d => {
            const nome = nomeOficial(d.disciplina);
            if (!disciplinas.includes(nome)) disciplinas.push(nome);
        }));

        const celula = (h, nome, linha) => {
            if (!h) return '-';
            const vertical = palavraVertical(h);
            if (vertical) return vertical[linha] || '-';
            const d = (h.disciplinas || []).find(x => nomeOficial(x.disciplina) === nome);
            if (!d) return '-';
            if (d.media_final === null && h.origem === 'andamento') {
                const parcial = mediaParcial({ disciplinas: [d] });
                return parcial === null ? '-' : `${nota(parcial)}*`;
            }
            return nota(d.media_final);
        };
        const cargaTotal = h => {
            if (!h) return '-';
            if (h.carga_horaria_total) return h.carga_horaria_total;
            const soma = (h.disciplinas || []).reduce((s, d) => s + (d.carga_horaria || 0), 0);
            return soma || '';
        };
        const mediaGlobal = h => {
            if (!h || palavraVertical(h)) return '-';
            if (h.media_geral === null && h.origem === 'andamento') { const p = mediaParcial(h); return p === null ? '-' : `${nota(p)}*`; }
            return nota(h.media_geral);
        };

        const quadro = `
            <table class="doc-tabela doc-historico-quadro">
                <thead>
                    <tr><th colspan="${SERIES_FUNDAMENTAL.length + 1}" style="text-align:center">ENSINO FUNDAMENTAL</th></tr>
                    <tr><th>DISCIPLINA</th>${SERIES_FUNDAMENTAL.map(n => `<th>${n}º ano</th>`).join('')}</tr>
                </thead>
                <tbody>
                    ${disciplinas.map((nome, i) => `<tr><td><strong>${esc(nome)}</strong></td>${SERIES_FUNDAMENTAL.map(n => `<td>${celula(porSerie[n], nome, i)}</td>`).join('')}</tr>`).join('')}
                </tbody>
                <tfoot>
                    <tr><td>C. H. (TOTAL)</td>${SERIES_FUNDAMENTAL.map(n => `<td>${cargaTotal(porSerie[n])}</td>`).join('')}</tr>
                    <tr><td>MÉDIA GLOBAL</td>${SERIES_FUNDAMENTAL.map(n => `<td>${mediaGlobal(porSerie[n])}</td>`).join('')}</tr>
                    <tr><td>Frequência (%)</td>${SERIES_FUNDAMENTAL.map(n => `<td>${porSerie[n] && porSerie[n].frequencia_percentual !== null && porSerie[n].frequencia_percentual !== undefined ? pct(porSerie[n].frequencia_percentual) : ''}</td>`).join('')}</tr>
                </tfoot>
            </table>`;

        const estabelecimentos = `
            <table class="doc-tabela">
                <thead><tr><th>SÉRIE</th><th>ANO</th><th>ESTABELECIMENTO</th><th>CIDADE</th><th>U.F</th></tr></thead>
                <tbody>${SERIES_FUNDAMENTAL.map(n => {
                    const h = porSerie[n];
                    if (!h) return `<tr><td><strong>${n}º ano</strong></td><td>-</td><td>-</td><td>-</td><td>-</td></tr>`;
                    const { cidade, uf } = separarCidadeUf(h.cidade_uf || e.cidade_uf);
                    return `<tr><td><strong>${n}º ano</strong></td><td>${h.ano}</td><td>${esc(h.escola || e.nome)}</td><td>${esc(cidade || '-')}</td><td>${esc(uf || '-')}</td></tr>`;
                }).join('')}</tbody>
            </table>`;

        // Observações: anos em Progressão Continuada + o que a secretaria registrou
        const anosApc = Object.values(porSerie).filter(h => palavraVertical(h) === 'APC').map(h => h.ano).sort();
        const observacoes = [];
        if (anosApc.length) {
            const lista = anosApc.length > 1 ? `${anosApc.slice(0, -1).join(', ')} e ${anosApc[anosApc.length - 1]}` : anosApc[0];
            observacoes.push(`O(A) aluno(a) foi Aprovado(a) em Progressão Continuada (APC) ${anosApc.length > 1 ? 'nos anos' : 'no ano'} de ${lista}. Em consonância à LDB 9.394/96, Resolução CEB/CEE/AL Nº 08/2007 e Portaria Nº 22/2008.`);
        }
        anos.filter(h => h.observacao).forEach(h => observacoes.push(`${h.ano}: ${h.observacao}`));
        if (Object.values(porSerie).some(h => h.origem === 'andamento')) observacoes.push('* Ano letivo em andamento: média parcial com as notas lançadas até a data de emissão.');

        // Texto do certificado
        const concluido = [...anos].reverse().find(h => h.resultado === 'aprovado' && serieNumero(h.serie_nome));
        const atual = anos.find(h => h.origem === 'andamento');
        const nat = separarCidadeUf(a.naturalidade);
        const naturalidade = a.naturalidade
            ? `natural de <strong>${esc(nat.cidade)}</strong>${nat.uf ? `, Estado de <strong>${esc(ESTADOS[nat.uf] || nat.uf)}</strong>` : ''}`
            : 'natural de ______________________';
        const nascimento = dataLonga(a.data_nascimento);
        const responsaveis = (r.responsaveis || []);
        const pais = responsaveis.filter(x => ['mae', 'pai'].includes(x.parentesco));
        const filiacaoTexto = (pais.length ? pais : responsaveis).map(x => `<strong>${esc(x.nome)}</strong>`).join(' e ')
            || (a.responsavel ? `<strong>${esc(a.responsavel)}</strong>` : '______________________');
        const situacao = concluido
            ? `concluiu o <strong>${serieNumero(concluido.serie_nome)}º ano</strong> do <strong>Ensino Fundamental I</strong>, no ano letivo de <strong>${concluido.ano}</strong>`
            : atual ? `encontra-se matriculado(a) no <strong>${esc(atual.serie_nome)}</strong>, no ano letivo de <strong>${atual.ano}</strong>`
                : 'não possui série concluída registrada nesta instituição';
        const local = `${separarCidadeUf(e.cidade_uf).cidade || ''}, ${dataExtenso()}.`;
        const assinaturas = `<div class="doc-assinaturas"><div>Secretário(a)</div><div>Diretor(a)</div></div>`;

        return {
            html: `
            ${cabecalho(e, 'Certificado de Conclusão de Série ou Grau Escolar e Histórico Escolar', '', true)}
            <section class="doc-caixa">
                <p class="doc-texto" style="margin-top:0">Certificamos que <strong>${esc(a.nome)}</strong>, ${naturalidade}, nascido(a) em <strong>${nascimento || '____/____/________'}</strong>, filho(a) de ${filiacaoTexto}, ${situacao}. Nos termos do artigo 24, inciso VII da Lei de Diretrizes e Bases da Educação Nacional nº 9.394/96, de dezembro de 1996. Conforme Histórico Escolar e observações constantes em anexo.</p>
                <p style="text-align:center;font-weight:600">${esc(local)}<br>Local e data</p>
                ${assinaturas}
            </section>
            <section class="doc-caixa">
                <h3 class="doc-caixa-titulo">Critério de apuração do rendimento escolar</h3>
                ${CRITERIO_APURACAO.map(t => `<p class="doc-paragrafo">${esc(t)}</p>`).join('')}
            </section>
            ${assinaturas}

            <div class="doc-quebra"></div>
            <section class="doc-secao"><div class="doc-rolagem">${quadro}</div></section>
            <section class="doc-secao"><div class="doc-rolagem">${estabelecimentos}</div></section>
            <section class="doc-obs-grade">
                <div class="doc-caixa">
                    <strong>Observações:</strong>
                    ${observacoes.length ? observacoes.map(o => `<p class="doc-paragrafo" style="text-indent:0;font-weight:600">${esc(o)}</p>`).join('') : '<p>&nbsp;</p>'}
                    <p style="text-align:right;font-weight:600;margin-top:24px">${esc(local)}</p>
                </div>
                <div class="doc-caixa" style="text-align:center;font-weight:600">Espaço reservado ao Órgão da Secretaria<br>da Educação e do Desporto.</div>
            </section>
            ${assinaturas}
            <p class="doc-emissao">Documento emitido pelo sistema escolar em ${new Date().toLocaleString('pt-BR')}.</p>`
        };
    }

    // ===== BOLETIM =====
    async function boletim(alunoId, ano) {
        const [r, e] = await Promise.all([api(`/alunos/${alunoId}/historico`), escola()]);
        const anos = r.anos || [];
        if (!anos.length) throw new Error('Nenhum boletim encontrado para este aluno.');
        const b = anos.find(h => h.ano === Number(ano)) || anos[anos.length - 1];
        const a = r.aluno;
        const linhas = (b.disciplinas || []).map(d => {
            const parcial = [d.b1, d.b2, d.b3, d.b4].filter(v => v !== null && v !== undefined);
            const m = d.media_final ?? (parcial.length ? parcial.reduce((s, v) => s + v, 0) / parcial.length : null);
            return `<tr><td>${esc(d.disciplina)}</td>${['b1', 'b2', 'b3', 'b4'].map(k => `<td class="${classeNota(d[k], 6)}">${nota(d[k])}</td>`).join('')}
                <td class="${classeNota(m, 6)}"><strong>${nota(m)}</strong></td></tr>`;
        }).join('') || '<tr><td colspan="6">Nenhuma nota lançada.</td></tr>';
        return {
            anos: anos.map(h => h.ano), ano: b.ano,
            html: `
            ${cabecalho(e, 'Boletim Escolar', `Ano letivo ${b.ano}`)}
            <section class="doc-secao"><div class="doc-dados">
                ${campo('Aluno(a)', `<strong>${esc(a.nome)}</strong>`)}
                ${campo('Matrícula', esc(a.matricula))}
                ${campo('Turma / série', esc(b.serie_nome))}
            </div></section>
            <section class="doc-secao">
                <h3>Notas</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Disciplina</th><th>1º Bim</th><th>2º Bim</th><th>3º Bim</th><th>4º Bim</th><th>Média</th></tr></thead>
                    <tbody>${linhas}</tbody>
                </table></div>
            </section>
            <section class="doc-secao"><div class="doc-resultado">
                <div><span>Média geral</span><strong>${nota(b.media_geral)}</strong></div>
                <div><span>Faltas</span><strong>${b.faltas ?? '–'}</strong></div>
                <div><span>Frequência</span><strong>${pct(b.frequencia_percentual)}</strong></div>
                <div><span>Resultado</span><strong>${resultado(b.resultado)}</strong></div>
            </div></section>
            ${rodape(e, ['Professor(a) / Coordenação', 'Responsável pelo aluno'])}`
        };
    }

    // ===== DECLARAÇÕES =====
    async function declaracao(alunoId, modelo) {
        const [a, r, e] = await Promise.all([api(`/alunos/${alunoId}`), api(`/alunos/${alunoId}/historico`), escola()]);
        const anos = r.anos || [];
        const atual = anos.find(h => h.origem === 'andamento') || anos[anos.length - 1] || {};
        const turma = atual.serie_nome || a.serie_nome || '________';
        const anoLetivo = atual.ano || new Date().getFullYear();
        const nasc = a.data_nascimento ? `, nascido(a) em <strong>${data(a.data_nascimento)}</strong>` : '';
        const resp = filiacao(r.responsaveis);
        const filho = resp !== '–' ? `, tendo como responsável(is) ${resp}` : '';
        const nome = `<strong>${esc(a.nome)}</strong>`;
        let titulo = 'Declaração de Matrícula';
        let texto = `Declaramos, para os devidos fins, que ${nome}${nasc}${filho}, matrícula nº <strong>${esc(a.matricula)}</strong>, está regularmente matriculado(a) nesta instituição de ensino, cursando o(a) <strong>${esc(turma)}</strong> no ano letivo de <strong>${anoLetivo}</strong>.`;
        if (modelo === 'frequencia') {
            titulo = 'Declaração de Frequência';
            texto = `Declaramos, para os devidos fins, que ${nome}${nasc}, matrícula nº <strong>${esc(a.matricula)}</strong>, aluno(a) do(a) <strong>${esc(turma)}</strong> no ano letivo de <strong>${anoLetivo}</strong>, frequenta regularmente as aulas desta instituição, com frequência de <strong>${pct(atual.frequencia_percentual)}</strong> até a presente data (${atual.faltas ?? 0} falta(s) em ${atual.dias_letivos ?? 0} dia(s) letivo(s) registrados).`;
        } else if (modelo === 'conclusao') {
            const concluido = [...anos].reverse().find(h => h.resultado === 'aprovado');
            if (!concluido) throw new Error('Este aluno ainda não tem ano letivo concluído com aprovação.');
            titulo = 'Declaração de Conclusão';
            texto = `Declaramos, para os devidos fins, que ${nome}${nasc}, matrícula nº <strong>${esc(a.matricula)}</strong>, concluiu com aprovação o(a) <strong>${esc(concluido.serie_nome)}</strong> no ano letivo de <strong>${concluido.ano}</strong> nesta instituição de ensino${concluido.media_geral !== null && concluido.media_geral !== undefined ? `, com média geral <strong>${nota(concluido.media_geral)}</strong>` : ''}.`;
        } else if (modelo === 'comportamento') {
            titulo = 'Declaração de Bom Comportamento';
            texto = `Declaramos, para os devidos fins, que ${nome}${nasc}, matrícula nº <strong>${esc(a.matricula)}</strong>, aluno(a) do(a) <strong>${esc(turma)}</strong> no ano letivo de <strong>${anoLetivo}</strong>, mantém bom comportamento e bom relacionamento com colegas, professores e funcionários desta instituição, nada constando em seus registros que o(a) desabone.`;
        }
        return {
            html: `
            ${cabecalho(e, titulo)}
            <p class="doc-texto">${texto}</p>
            <p class="doc-texto">Por ser verdade, firmamos a presente declaração.</p>
            ${rodape(e)}`
        };
    }

    const GERADORES = { ficha, historico, boletim, declaracao };
    const TITULOS = { ficha: 'Ficha Individual', historico: 'Histórico Escolar', boletim: 'Boletim', declaracao: 'Declaração' };

    // ===== página documento.html =====
    async function iniciarPagina() {
        const params = new URLSearchParams(window.location.search);
        const tipo = params.get('tipo') || 'ficha';
        const alunoId = parseInt(params.get('aluno'), 10);
        const folha = document.getElementById('doc-folha');
        const seletorAno = document.getElementById('doc-ano');
        document.getElementById('doc-barra-titulo').textContent = TITULOS[tipo] || 'Documento';

        if (!localStorage.getItem('access_token')) {
            window.location.href = 'login.html';
            return;
        }
        if (!GERADORES[tipo] || !alunoId) {
            folha.innerHTML = '<p class="doc-mensagem erro">Documento ou aluno não informado.</p>';
            return;
        }

        async function desenhar(ano) {
            folha.innerHTML = '<p class="doc-mensagem">Carregando…</p>';
            try {
                const doc = await GERADORES[tipo](alunoId, tipo === 'declaracao' ? params.get('modelo') : ano);
                folha.innerHTML = doc.html;
                document.title = `${TITULOS[tipo]} – ${folha.querySelector('.doc-dados strong, .doc-texto strong')?.textContent || ''}`;
                if (doc.anos && doc.anos.length > 1) {
                    seletorAno.innerHTML = doc.anos.map(a => `<option value="${a}" ${a === doc.ano ? 'selected' : ''}>Ano ${a}</option>`).join('');
                    seletorAno.hidden = false;
                }
            } catch (erro) {
                folha.innerHTML = `<p class="doc-mensagem erro">${esc(erro.message)}</p>`;
            }
        }

        seletorAno.addEventListener('change', () => {
            params.set('ano', seletorAno.value);
            history.replaceState(null, '', `?${params}`);
            desenhar(seletorAno.value);
        });
        document.getElementById('doc-imprimir').addEventListener('click', () => window.print());
        document.getElementById('doc-voltar').addEventListener('click', ev => {
            ev.preventDefault();
            if (history.length > 1) history.back(); else window.close();
        });
        await desenhar(params.get('ano'));
    }

    // Abre o documento numa nova aba (funciona igual no celular, tablet e computador)
    function abrir(tipo, alunoId, extras = {}) {
        if (!alunoId) { alert('Selecione um aluno.'); return; }
        const params = new URLSearchParams({ tipo, aluno: alunoId, ...extras });
        window.open(`documento.html?${params}`, '_blank', 'noopener');
    }

    return { iniciarPagina, abrir, ficha, historico, boletim, declaracao };
})();

// Na página documento.html o documento é montado sozinho (sem script inline, compatível com CSP)
if (document.body && document.body.classList.contains('pagina-documento')) {
    Documentos.iniciarPagina();
}
