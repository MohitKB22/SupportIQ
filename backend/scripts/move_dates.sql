-- Moves every time in the sample data forward by the age of the data, so "2 h left" is still 2 h left.
SELECT set_config('demo.age', (now() - to_timestamp(:made))::text, false) \g /dev/null
DO $$
DECLARE t record;
BEGIN
  FOR t IN
    SELECT table_name, string_agg(format('%1$I = %1$I + %2$L::interval', column_name, current_setting('demo.age')), ', ') AS sets
    FROM information_schema.columns WHERE table_schema = 'public' AND data_type = 'timestamp with time zone' GROUP BY table_name
  LOOP
    EXECUTE format('UPDATE %I SET %s', t.table_name, t.sets);
  END LOOP;
END $$;
