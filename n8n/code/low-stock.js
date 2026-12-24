const SHOWN = 20;
const rows = $input.all().map((item) => item.json).filter((row) => row.sku);
if (rows.length === 0) return [];
const line = (row) => {
	const until = row.left > 0 ? `вистачить на ${Math.floor(row.days_left)} дн.` : 'закінчилося';
	return `• ${safe(row.name)}: лишилося ${row.left}, ${until} (за місяць продали ${row.sold_in_30_days})`;
};
return message(
	'<b>Час замовляти в постачальника</b>',
	...rows.slice(0, SHOWN).map(line),
	rows.length > SHOWN && `… і ще ${rows.length - SHOWN}`,
);
