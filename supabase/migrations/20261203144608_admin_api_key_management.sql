-- Administrator-only customer API-key management.
-- The RPCs are callable only with the server-side service_role credential and
-- independently verify that the actor is an active, unexpired admin API key.

create or replace function public.geolens_admin_create_api_key(
  p_actor_api_key_id uuid,
  p_key_hash text,
  p_key_prefix text,
  p_owner_label text,
  p_plan text,
  p_requests_per_minute integer,
  p_requests_per_day integer,
  p_expires_at timestamptz default null
)
returns jsonb
language plpgsql
security definer
set search_path = pg_catalog, geolens_private
as $function$
declare
  v_key geolens_private.api_keys%rowtype;
begin
  if not exists (
    select 1 from geolens_private.api_keys a
    where a.id = p_actor_api_key_id
      and a.plan = 'admin'
      and a.status = 'active'
      and (a.expires_at is null or a.expires_at > now())
  ) then
    raise exception using errcode = '42501', message = 'Active administrator key required';
  end if;

  if p_key_hash !~ '^[0-9a-f]{64}$' then
    raise exception using errcode = '22023', message = 'Invalid key hash';
  end if;
  if p_key_prefix is null or length(p_key_prefix) < 8 or length(p_key_prefix) > 32 then
    raise exception using errcode = '22023', message = 'Invalid key prefix';
  end if;
  if p_owner_label is null or length(btrim(p_owner_label)) < 1 or length(p_owner_label) > 100 then
    raise exception using errcode = '22023', message = 'Owner label must be 1-100 characters';
  end if;
  if p_plan not in ('free', 'pro') then
    raise exception using errcode = '22023', message = 'Customer keys must use free or pro plan';
  end if;
  if p_requests_per_minute < 1 or p_requests_per_minute > 600
     or p_requests_per_day < 1 or p_requests_per_day > 100000 then
    raise exception using errcode = '22023', message = 'Requested limits are outside allowed bounds';
  end if;
  if p_expires_at is not null and p_expires_at <= now() then
    raise exception using errcode = '22023', message = 'Expiry must be in the future';
  end if;

  insert into geolens_private.api_keys
    (key_hash, key_prefix, owner_label, plan, status,
     requests_per_minute, requests_per_day, expires_at)
  values
    (p_key_hash, p_key_prefix, btrim(p_owner_label), p_plan, 'active',
     p_requests_per_minute, p_requests_per_day, p_expires_at)
  returning * into v_key;

  return jsonb_build_object(
    'id', v_key.id,
    'key_prefix', v_key.key_prefix,
    'owner_label', v_key.owner_label,
    'plan', v_key.plan,
    'status', v_key.status,
    'requests_per_minute', v_key.requests_per_minute,
    'requests_per_day', v_key.requests_per_day,
    'created_at', v_key.created_at,
    'expires_at', v_key.expires_at
  );
end;
$function$;

create or replace function public.geolens_admin_list_api_keys(
  p_actor_api_key_id uuid
)
returns jsonb
language plpgsql
security definer
set search_path = pg_catalog, geolens_private
as $function$
declare
  v_result jsonb;
begin
  if not exists (
    select 1 from geolens_private.api_keys a
    where a.id = p_actor_api_key_id
      and a.plan = 'admin'
      and a.status = 'active'
      and (a.expires_at is null or a.expires_at > now())
  ) then
    raise exception using errcode = '42501', message = 'Active administrator key required';
  end if;

  select coalesce(
    jsonb_agg(
      jsonb_build_object(
        'id', k.id,
        'key_prefix', k.key_prefix,
        'owner_label', k.owner_label,
        'plan', k.plan,
        'status', k.status,
        'requests_per_minute', k.requests_per_minute,
        'requests_per_day', k.requests_per_day,
        'created_at', k.created_at,
        'expires_at', k.expires_at,
        'revoked_at', k.revoked_at,
        'last_used_at', k.last_used_at,
        'requests_last_30d', coalesce(u.request_count, 0),
        'errors_last_30d', coalesce(u.error_count, 0)
      ) order by k.created_at desc
    ),
    '[]'::jsonb
  )
  into v_result
  from geolens_private.api_keys k
  left join lateral (
    select count(*)::integer as request_count,
           count(*) filter (where e.outcome <> 'success')::integer as error_count
    from geolens_private.usage_events e
    where e.api_key_id = k.id
      and e.created_at >= now() - interval '30 days'
  ) u on true;

  return v_result;
end;
$function$;

create or replace function public.geolens_admin_revoke_api_key(
  p_actor_api_key_id uuid,
  p_target_api_key_id uuid
)
returns jsonb
language plpgsql
security definer
set search_path = pg_catalog, geolens_private
as $function$
declare
  v_count integer;
begin
  if not exists (
    select 1 from geolens_private.api_keys a
    where a.id = p_actor_api_key_id
      and a.plan = 'admin'
      and a.status = 'active'
      and (a.expires_at is null or a.expires_at > now())
  ) then
    raise exception using errcode = '42501', message = 'Active administrator key required';
  end if;

  update geolens_private.api_keys
     set status = 'revoked',
         revoked_at = coalesce(revoked_at, now())
   where id = p_target_api_key_id
     and plan <> 'admin'
     and status <> 'revoked';

  get diagnostics v_count = row_count;
  return jsonb_build_object('revoked', v_count = 1, 'api_key_id', p_target_api_key_id);
end;
$function$;

revoke all on function public.geolens_admin_create_api_key(uuid,text,text,text,text,integer,integer,timestamptz) from public, anon, authenticated;
revoke all on function public.geolens_admin_list_api_keys(uuid) from public, anon, authenticated;
revoke all on function public.geolens_admin_revoke_api_key(uuid,uuid) from public, anon, authenticated;
grant execute on function public.geolens_admin_create_api_key(uuid,text,text,text,text,integer,integer,timestamptz) to service_role;
grant execute on function public.geolens_admin_list_api_keys(uuid) to service_role;
grant execute on function public.geolens_admin_revoke_api_key(uuid,uuid) to service_role;
