-- Supabase created public.rls_auto_enable() with the project: an event-trigger function that
-- turns on RLS for new tables in public. It is SECURITY DEFINER and, by default, executable by
-- anon and authenticated through /rest/v1/rpc. Event triggers do not need EXECUTE grants to fire,
-- so revoking them removes the API exposure without changing what the trigger does.

revoke execute on function public.rls_auto_enable() from public, anon, authenticated;
