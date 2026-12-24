const form = $('Website form').first().json.body;
const lead = $('Create the lead').first().json.body;
return message(
	`<b>${lead.created ? 'Нова заявка з сайту' : 'Клієнт пише з сайту ще раз'}</b>`,
	`${safe(form.name)}, ${safe(form.phone)}`,
	form.message && safe(form.message, 1000),
	form.page && `Сторінка: ${safe(form.page)}`,
	link(`crm/${lead.id}`, 'Відкрити в Odoo'),
);
