// A trigger that fails comes without an execution.
const { workflow, execution, trigger } = $input.first().json;
const error = execution?.error ?? trigger?.error ?? {};
return message(
	`<b>Автоматизація зламалася: ${safe(workflow?.name)}</b>`,
	execution?.lastNodeExecuted && `Крок: ${safe(execution.lastNodeExecuted)}`,
	`Помилка: ${safe(error.message ?? 'невідома', 600)}`,
	execution?.id && `Виконання № ${safe(execution.id)} у n8n`,
);
