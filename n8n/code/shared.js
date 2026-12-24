// Before every script here. The messages are HTML: n8n's Telegram node would otherwise send them
// as Markdown, where one underscore in a name or an error makes Telegram refuse the whole message.
const safe = (value, longest = 300) =>
	String(value ?? '').slice(0, longest)
		.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const link = (path, title) => `<a href="<<ODOO_PUBLIC_URL>>/odoo/${path}">${title}</a>`;
const message = (...lines) => [{ json: { text: lines.filter(Boolean).join('\n') } }];
const money = (value) => Number(value).toLocaleString('uk-UA', { maximumFractionDigits: 0 });
