-- A copy for testing sends nothing, also when somebody puts its jobs on again.
UPDATE automation_configuration
   SET state = 'done'
 WHERE state IN ('periodic', 'ondemand');

UPDATE mailing_mailing
   SET mail_server_id = NULL
 WHERE pan_configuration_id IS NOT NULL;

UPDATE mail_mail
   SET state = 'cancel'
 WHERE state = 'outgoing'
   AND pan_record_step_id IS NOT NULL;
