// Loads the credentials and the workflows into n8n's database, before n8n starts and after every
// update. A workflow is loaded again only when its file has changed, so what people have changed in
// n8n stays until then.
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { promisify } from 'node:util';

const run = promisify(execFile);
const HERE = import.meta.dirname;

function setting(name, fallback) {
	const value = process.env[name] || fallback;
	if (!value) throw new Error(`${name} is empty: run make up`);
	return value;
}

const header = (id, name, value) => ({
	id, name, type: 'httpHeaderAuth', data: { name: 'Authorization', value },
});

function credentials() {
	return [
		header('OdooAutomation01', 'Odoo: обліковий запис n8n', `bearer ${setting('ODOO_AUTOMATION_KEY')}`),
		header('HubAutomation001', 'Хаб: токен автоматизацій', `Bearer ${setting('AUTOMATION_TOKEN')}`),
		header('TeamNoticeToken1', 'Токен, з яким хаб приходить у n8n', `Bearer ${setting('TEAM_WEBHOOK_TOKEN')}`),
		header('LeadFormToken001', 'Токен форми на сайті', `Bearer ${setting('LEAD_FORM_TOKEN')}`),
		{
			id: 'TeamTelegram0001',
			name: 'Telegram: чат команди',
			type: 'telegramApi',
			data: {
				accessToken: setting('TEAM_BOT_TOKEN'),
				baseUrl: setting('TELEGRAM_URL', 'https://api.telegram.org'),
			},
		},
	];
}

function workflows() {
	const words = {
		TEAM_CHAT_ID: setting('TEAM_CHAT_ID'),
		TIME_ZONE: setting('TIME_ZONE', 'Europe/Kyiv'),
		ODOO_PUBLIC_URL: setting('ODOO_PUBLIC_URL'),
	};
	return readdirSync(join(HERE, 'workflows')).filter((file) => file.endsWith('.json')).map((file) => {
		const text = readFileSync(join(HERE, 'workflows', file), 'utf8').replace(/<<([A-Z_]+)>>/g, (_, name) => {
			if (!(name in words)) throw new Error(`${file}: nobody fills in <<${name}>>`);
			return JSON.stringify(words[name]).slice(1, -1);
		});
		const loadedFrom = createHash('sha256').update(text).digest('hex').slice(0, 16);
		return { ...JSON.parse(text), meta: { loadedFrom } };
	});
}

async function n8n(...args) {
	try {
		return (await run('n8n', args, { maxBuffer: 64 * 1024 * 1024 })).stdout;
	} catch (error) {
		throw new Error(`n8n ${args[0]} failed:\n${error.stdout}\n${error.stderr}`);
	}
}

async function whatIsThere(folder) {
	const file = join(folder, 'there.json');
	try {
		await n8n('export:workflow', '--all', `--output=${file}`);
	} catch (error) {
		if (/No workflows found/i.test(error.message)) return new Map();
		throw error;
	}
	return new Map(JSON.parse(readFileSync(file, 'utf8')).map((flow) => [flow.id, flow]));
}

const folder = mkdtempSync(join(tmpdir(), 'setup-'));
try {
	writeFileSync(join(folder, 'credentials.json'), JSON.stringify(credentials()), { mode: 0o600 });
	await n8n('import:credentials', `--input=${join(folder, 'credentials.json')}`);
	const there = await whatIsThere(folder);
	const changed = workflows().filter((flow) => there.get(flow.id)?.meta?.loadedFrom !== flow.meta.loadedFrom);
	if (changed.length > 0) {
		mkdirSync(join(folder, 'workflows'));
		for (const flow of changed) writeFileSync(join(folder, 'workflows', `${flow.id}.json`), JSON.stringify(flow));
		await n8n('import:workflow', '--separate', `--input=${join(folder, 'workflows')}`);
		// The import leaves them switched off.
		for (const flow of changed) await n8n('publish:workflow', `--id=${flow.id}`);
		// The command ends well also when n8n has refused.
		const now = await whatIsThere(folder);
		const silent = changed.filter((flow) => !now.get(flow.id)?.active).map((flow) => flow.name);
		if (silent.length > 0) throw new Error(`n8n did not publish: ${silent.join(', ')}`);
	}
	console.log(`n8n is set up: ${changed.length} workflows loaded, ${there.size} were there`);
} finally {
	rmSync(folder, { recursive: true, force: true });
}
