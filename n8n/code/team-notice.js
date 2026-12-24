const NAMES = {
	channel: 'Канал', reason: 'Причина', why: 'Причина', marketplace: 'Маркетплейс',
	id: 'Номер замовлення там', order: 'Замовлення', action: 'Дія', tracking: 'Накладна',
	goods: 'Товари', text: 'Текст', error: 'Помилка', attempts: 'Спроб',
};
const WORDS = {
	channel: { web: 'сайт', telegram: 'Telegram', instagram: 'Instagram', messenger: 'Messenger' },
	reason: {
		asked_for_person: 'просить людину',
		complaint: 'скарга',
		return: 'повернення або обмін',
		order_change: 'зміна замовлення',
		unknown_answer: 'помічник не знає відповіді',
		assistant_failed: 'помічник не впорався',
		budget: 'денний бюджет помічника вичерпано',
	},
	marketplace: { rozetka: 'Rozetka', prom: 'Prom' },
	action: { accept: 'прийняти', cancel: 'скасувати', ship: 'передати номер накладної' },
};
const { kind, title, details = {} } = $input.first().json.body;
const { waiting_since: since, problems = [], conversation, job, ...facts } = details;
const chats = link('chats', 'Відкрити чати в Odoo');
const advice = {
	customer_waits: link('chats', 'Відповісти в Odoo'),
	order_failed: chats,
	order_to_check: link('marketplace-orders-to-check', 'Перевірити в Odoo'),
	cancelled_too_late: 'Поверніть посилку в кабінеті Нової пошти або домовтеся з покупцем.',
	assistant_silent: chats,
	news_not_delivered:
		'Програмі Meta дозволяє писати лише добу після повідомлення клієнта, а людині сім днів. ' +
		`Напишіть самі або зателефонуйте. ${chats}`,
	not_sent: `У чатах ці повідомлення позначено як недоставлені. ${chats}`,
	onec_failed: '1С надішле файл ще раз під час наступного обміну.',
	routine_failed: 'Хаб пробує далі сам. Який сервіс не відповідає, скаже <code>make status</code>.',
	job_failed: `Виконати ще раз: <code>docker compose exec api hub retry ${safe(job)}</code>`,
};
return message(
	`<b>${safe(title)}</b>`,
	// A new kind of news must not get lost because nobody has taught n8n about it.
	...Object.entries(facts).filter(([, value]) => value !== null).map(
		([name, value]) => `${safe(NAMES[name] ?? name)}: ${safe(WORDS[name]?.[value] ?? value)}`,
	),
	since && `Чекає з ${DateTime.fromISO(since).setZone('<<TIME_ZONE>>').toFormat('HH:mm')}`,
	...problems.slice(0, 10).map((problem) => `• ${safe(problem, 200)}`),
	conversation && `ID у хабі: ${safe(conversation)}`,
	advice[kind.split(':')[0]],
);
