-- `odoo neutralize` makes a harmless copy of a shop. This one must not speak to the shop's hub.
DELETE FROM ir_config_parameter
 WHERE key IN ('commerce_hub.url', 'commerce_hub.secret');
-- Connected to another hub later, it does not send what was meant for the first one.
UPDATE commerce_outbox
   SET state = 'failed',
       last_error = 'This is a copy of the shop'
 WHERE state = 'pending';
