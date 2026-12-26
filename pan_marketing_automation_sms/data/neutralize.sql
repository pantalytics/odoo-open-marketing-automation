-- A copy for testing sends nothing. The campaigns are stopped by pan_marketing_automation.
UPDATE sms_sms
   SET state = 'canceled'
 WHERE state = 'outgoing'
   AND pan_record_step_id IS NOT NULL;
