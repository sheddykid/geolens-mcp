alter table geolens_private.usage_events add column if not exists oauth_user_id uuid references auth.users(id) on delete set null;
create index if not exists usage_events_oauth_user_created_idx on geolens_private.usage_events(oauth_user_id,created_at desc) where oauth_user_id is not null;
create table if not exists geolens_private.oauth_rate_limit_buckets(user_id uuid not null references auth.users(id) on delete cascade,window_seconds integer not null check(window_seconds in(60,86400)),window_start timestamptz not null,request_count integer not null default 0 check(request_count>=0),primary key(user_id,window_seconds,window_start));
alter table geolens_private.oauth_rate_limit_buckets enable row level security;
revoke all on geolens_private.oauth_rate_limit_buckets from public,anon,authenticated;
grant all on geolens_private.oauth_rate_limit_buckets to service_role;
create or replace function public.geolens_check_oauth_user_limits(p_user_id uuid,p_requests_per_minute integer default 10,p_requests_per_day integer default 500) returns table(allowed boolean,minute_count integer,day_count integer) language plpgsql security definer set search_path=pg_catalog,geolens_private as $$
declare v_now timestamptz:=now(); v_minute_start timestamptz; v_day_start timestamptz; v_minute integer; v_day integer;
begin
if p_user_id is null or p_requests_per_minute<1 or p_requests_per_minute>600 or p_requests_per_day<1 or p_requests_per_day>100000 then raise exception using errcode='22023',message='Invalid OAuth quota parameters'; end if;
v_minute_start:=to_timestamp(floor(extract(epoch from v_now)/60)*60); v_day_start:=to_timestamp(floor(extract(epoch from v_now)/86400)*86400);
insert into geolens_private.oauth_rate_limit_buckets values(p_user_id,86400,v_day_start,1) on conflict(user_id,window_seconds,window_start) do update set request_count=geolens_private.oauth_rate_limit_buckets.request_count+1 returning request_count into v_day;
if v_day>p_requests_per_day then return query select false,0,v_day; return; end if;
insert into geolens_private.oauth_rate_limit_buckets values(p_user_id,60,v_minute_start,1) on conflict(user_id,window_seconds,window_start) do update set request_count=geolens_private.oauth_rate_limit_buckets.request_count+1 returning request_count into v_minute;
return query select v_minute<=p_requests_per_minute,v_minute,v_day;
end; $$;
create or replace function public.geolens_record_oauth_usage(p_user_id uuid,p_tool_name text,p_outcome text,p_duration_ms integer default null,p_request_id text default null) returns void language sql security definer set search_path=pg_catalog,geolens_private as $$
insert into geolens_private.usage_events(api_key_id,oauth_user_id,tool_name,outcome,duration_ms,input_bytes,request_id) values(null,p_user_id,left(coalesce(p_tool_name,'mcp_http_request'),80),p_outcome,p_duration_ms,null,left(p_request_id,120)); $$;
revoke all on function public.geolens_check_oauth_user_limits(uuid,integer,integer) from public,anon,authenticated;
revoke all on function public.geolens_record_oauth_usage(uuid,text,text,integer,text) from public,anon,authenticated;
grant execute on function public.geolens_check_oauth_user_limits(uuid,integer,integer) to service_role;
grant execute on function public.geolens_record_oauth_usage(uuid,text,text,integer,text) to service_role;