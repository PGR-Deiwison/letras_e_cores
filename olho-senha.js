// Botão com ícone de olho para mostrar/ocultar a senha digitada.
// Ao carregar, aplica-se a todo <input type="password"> da página; campos criados depois
// (modais) podem chamar window.adicionarOlhoSenha(input).
(function () {
    const OLHO = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
    const OLHO_FECHADO = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';

    function adicionarOlhoSenha(input) {
        if (!input || input.dataset.olho === 'ok') return;
        input.dataset.olho = 'ok';
        const caixa = document.createElement('div');
        caixa.className = 'campo-senha';
        caixa.style.position = 'relative';
        input.parentNode.insertBefore(caixa, input);
        caixa.appendChild(input);
        input.style.paddingRight = '52px';

        const botao = document.createElement('button');
        botao.type = 'button';
        botao.className = 'btn-olho';
        botao.style.cssText = 'position:absolute;top:50%;right:6px;transform:translateY(-50%);width:42px;height:42px;' +
            'border:none;background:transparent;color:#4a7c59;border-radius:8px;cursor:pointer;display:flex;' +
            'align-items:center;justify-content:center;padding:0;';
        const atualizar = () => {
            const visivel = input.type === 'text';
            botao.innerHTML = visivel ? OLHO_FECHADO : OLHO;
            botao.querySelector('svg').style.cssText = 'width:22px;height:22px;';
            botao.setAttribute('aria-label', visivel ? 'Ocultar senha' : 'Mostrar senha');
            botao.title = visivel ? 'Ocultar senha' : 'Mostrar senha';
            botao.setAttribute('aria-pressed', visivel ? 'true' : 'false');
        };
        botao.addEventListener('click', () => {
            const fim = input.selectionEnd;
            input.type = input.type === 'password' ? 'text' : 'password';
            atualizar();
            input.focus();
            try { input.setSelectionRange(fim, fim); } catch (e) { /* alguns tipos não aceitam */ }
        });
        // Ao enviar o formulário, volta a esconder (evita deixar a senha visível na tela)
        if (input.form) input.form.addEventListener('submit', () => { input.type = 'password'; atualizar(); });
        atualizar();
        caixa.appendChild(botao);
    }

    window.adicionarOlhoSenha = adicionarOlhoSenha;
    function aplicarEmTodos() {
        document.querySelectorAll('input[type="password"]').forEach(adicionarOlhoSenha);
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', aplicarEmTodos);
    else aplicarEmTodos();
})();
