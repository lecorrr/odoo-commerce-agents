const CHANNELS = { web: 'сайт', telegram: 'Telegram', instagram: 'Instagram', messenger: 'Messenger' };
const shop = $('Yesterday in Odoo').first().json;
const hub = $('Yesterday in the hub').first().json;
const day = $now.setZone('<<TIME_ZONE>>').minus({ days: 1 }).setLocale('uk').toFormat('d MMMM');

const channels = Object.entries(shop.by_channel)
	.map(([name, count]) => `${CHANNELS[name] ?? safe(name)} ${count}`).join(', ');
const toDo = [
	shop.drafts_to_check && `${link('orders-to-check', 'замовлень від помічника')}: ${shop.drafts_to_check}`,
	shop.marketplace_drafts
		&& `${link('marketplace-orders-to-check', 'замовлень із маркетплейсів')}: ${shop.marketplace_drafts}`,
	hub.waiting_now && `${link('chats', 'клієнтів чекають на людину')}: ${hub.waiting_now}`,
	shop.parcels_refused && `відмов від посилок за день: ${shop.parcels_refused}`,
	shop.undelivered_events && `${link('hub-events', 'подій не дійшли до хаба')}: ${shop.undelivered_events}`,
	hub.failed_jobs && `завдань хаба не вдалося: ${hub.failed_jobs}`,
	shop.keys_end_in_days !== null && shop.keys_end_in_days < 14
		&& `ключі від Odoo скоро закінчаться, днів лишилося: ${shop.keys_end_in_days}. На сервері: make keys`,
].filter(Boolean);

return message(
	`<b>Учора, ${day}</b>`,
	`Замовлень: ${shop.orders} на ${money(shop.revenue)} грн, з них через помічника ${shop.orders_from_assistant}`,
	`Розмов: ${hub.conversations}${channels && ` (${channels})`}`,
	`Передано людям: ${shop.handed_over}, із запізненням відповіли: ${shop.answered_late}`,
	`Помічник коштував $${Number(hub.cost_usd).toFixed(2)}`,
	toDo.length > 0 && `\nПотребує уваги:\n${toDo.map((text) => `• ${text}`).join('\n')}`,
);
