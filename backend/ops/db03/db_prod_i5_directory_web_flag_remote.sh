#!/usr/bin/env bash
# D-016 — I5 directory web lookup flag toggle (SEDI_DIRECTORY_WEB_LOOKUP_ENABLED).
# PHASE: PREFLIGHT | ACTIVATE | KILL_SWITCH. ONLY this env key changes; same image is recreated
# (pinned SHA+digest). NO migration, NO image change. Never prints env values other than this flag.
set -Eeuo pipefail
s() { echo "WEBFLAG|$1|$2"; }
: "${DEPLOY_PATH:?}" "${PHASE:?}" "${IMAGE_SHA:?}" "${IMAGE_DIGEST:?}"
echo "${IMAGE_SHA}" | grep -Eq '^[0-9a-f]{40}$'
echo "${IMAGE_DIGEST}" | grep -Eq '^sha256:[0-9a-f]{64}$'
ENV_FILE="/etc/sedi/sedi-backend.env"
FLAG="${FLAG_NAME:-SEDI_DIRECTORY_WEB_LOOKUP_ENABLED}"
case "${FLAG}" in
  SEDI_DIRECTORY_WEB_LOOKUP_ENABLED|SEDI_SCIS_SEMANTIC_INDEX_ENABLED|SEDI_INTELLIGENCE_ORCHESTRATOR_V1) ;;
  SEDI_I10_CONTEXTUAL_FOLLOWUP_ENABLED|SEDI_ATTACHMENTS_ENABLED|SEDI_MEMORY_LLM_EXTRACTION_ENABLED|SEDI_DAILY_INITIATIVE_ENABLED) ;;
  SEDI_EVENT_REMINDER_SCHEDULER_ENABLED) ;;
  SEDI_I8_WEEKLY_REVIEW_ENABLED|SEDI_I8_MOTIVATION_ENABLED|SEDI_I8_TODAY_NOTIFY_ENABLED) ;;  # R-133 P3b: the «حساب امروز» push
  SEDI_I5_LINK_DISCOVERY_ENABLED|SEDI_PUBLIC_WEB_LOOKUP_ENABLED|SEDI_HEALTH_RESEARCH_ENABLED|SEDI_HEALTH_RESEARCH_STORE_ENABLED) ;;  # R-153 2b: explicit «search it» health education (default OFF)
  SEDI_I7_PERIOD_SUMMARY_JOBS_ENABLED|SEDI_EVENT_CARE_NOTIFS_ENABLED|SEDI_CARE_NAV_MEMORY_FIRST_ENABLED|SEDI_SITE_READERS_ENABLED|SEDI_USAGE_METERING_ENABLED|SEDI_ENTITLEMENT_ENFORCE_ENABLED|SEDI_PAYMENTS_ENABLED) ;;  # R-138 plans (default OFF); R-021: I7 daily/weekly/monthly/yearly memory summaries (deterministic compression, consent-gated)
  SEDI_EXERCISE_MEDIA_ENABLED|SEDI_EXERCISE_LIBRARY_GROWTH_ENABLED) ;;  # R-158/R-161: exercise picture/video search + weekly library growth (default OFF; ON = Tier 2 sentence)
  SEDI_VOICE_SPEAK_ENABLED|SEDI_MEDIA_RETAIN_AUDIO_ENABLED|SEDI_VOICE_LOCAL_FA_ENABLED) ;;  # R-184/R-185 V1b: Sedi's reader POST /voice/speak (default OFF; ON = Tier 2 sentence; needs the production OpenAI key to allow gpt-audio)
  *) echo "FLAG_NOT_ALLOWED"; exit 2 ;;
esac
s "flag_name" "${FLAG}"
# R-021: the attachments flag needs the user_attachments table (migration 090); the other flags work on 089 or 090.
case "${FLAG}" in
  SEDI_ATTACHMENTS_ENABLED) ALLOWED_HEADS="090_i7_user_attachments 091_r138_plans_usage_payments" ;;
  SEDI_USAGE_METERING_ENABLED|SEDI_ENTITLEMENT_ENFORCE_ENABLED|SEDI_PAYMENTS_ENABLED) ALLOWED_HEADS="091_r138_plans_usage_payments" ;;  # R-138: needs the 091 tables
  *) ALLOWED_HEADS="089_i5_directory_doctor_feedback 090_i7_user_attachments 091_r138_plans_usage_payments" ;;
esac

psql_prod() {
  docker exec sedi-postgres psql -U "$(docker exec sedi-postgres printenv POSTGRES_USER)" \
    -d "$(docker exec sedi-postgres printenv POSTGRES_DB)" -tA -c "$1" | tr -d '\r'
}
rootfs_sha() {
  local j; j="$(docker image inspect "$1" --format '{{json .RootFS.Layers}}')"
  printf '%s' "${j}" | sha256sum | awk '{print $1}'
}
require_identity() {
  [ -f "${ENV_FILE}" ] || { s "env_file" "MISSING"; return 1; }
  local img id
  img="$(docker inspect sedi-backend --format '{{.Config.Image}}')"
  id="$(docker inspect sedi-backend --format '{{.Image}}')"
  echo "${img}" | grep -Fq "${IMAGE_SHA}" || { s "image_tag_guard" "FAIL"; return 10; }
  local digests rev
  digests="$(docker image inspect "${id}" --format '{{range .RepoDigests}}{{println .}}{{end}}' | tr '
' ' ')"
  rev="$(docker image inspect "${id}" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')"
  s "running_oci_revision" "${rev}"
  if echo "${digests}" | grep -Fq "${IMAGE_DIGEST}"; then
    s "image_digest_guard" "PASS"
  elif [ "${rev}" = "${IMAGE_SHA}" ]; then
    # Secure-transfer deploys load an archive; the deploy job verified the digest before transfer.
    s "image_digest_guard" "PASS_BY_OCI_REVISION"
  elif [ -n "${ROOTFS_SHA256:-}" ] && echo "${ROOTFS_SHA256}" | grep -Eq '^[0-9a-f]{64}$' && [ "$(rootfs_sha "${id}")" = "${ROOTFS_SHA256}" ]; then
    # Archive-loaded image: the content-addressed rootfs layer list must match the registry image exactly.
    s "image_digest_guard" "PASS_VIA_ROOTFS_LAYERS"
  else
    s "image_digest_guard" "FAIL"; return 11
  fi
  local head; head="$(psql_prod "SELECT version_num FROM alembic_version;")"
  s "alembic_head" "${head}"
  echo " ${ALLOWED_HEADS} " | grep -Fq " ${head} " || return 12
  curl -fsS http://127.0.0.1:8000/healthz >/dev/null && s "health" "PASS"
}
flag_state() {
  local f r
  f="$(grep -E "^${FLAG}=" "${ENV_FILE}" | tail -n1 | cut -d= -f2- || true)"
  r="$(docker exec sedi-backend printenv "${FLAG}" 2>/dev/null || true)"
  s "flag_file" "${f:-ABSENT}"
  s "flag_runtime" "${r:-ABSENT}"
}
install_env_file() {
  local src="$1" dest_dir dest_base owner group mode img_ref
  dest_dir="$(dirname "${ENV_FILE}")"; dest_base="$(basename "${ENV_FILE}")"
  owner="$(stat -c '%u' "${ENV_FILE}")"; group="$(stat -c '%g' "${ENV_FILE}")"
  mode="$(stat -c '%a' "${ENV_FILE}" 2>/dev/null || echo 600)"
  if [ -w "${ENV_FILE}" ] && [ -w "${dest_dir}" ]; then
    mv "${src}" "${ENV_FILE}"; chmod "${mode}" "${ENV_FILE}" || chmod 600 "${ENV_FILE}"; return 0
  fi
  img_ref="$(docker inspect sedi-backend --format '{{.Config.Image}}')"
  docker run --rm --entrypoint sh -v "${src}:/tmp/new.env:ro" -v "${dest_dir}:/mnt/sedi_env" "${img_ref}" \
    -c "cp /tmp/new.env /mnt/sedi_env/${dest_base}.wftmp && chown ${owner}:${group} /mnt/sedi_env/${dest_base}.wftmp && chmod ${mode} /mnt/sedi_env/${dest_base}.wftmp && mv /mnt/sedi_env/${dest_base}.wftmp /mnt/sedi_env/${dest_base}"
  rm -f "${src}"
}
set_flag_and_recreate() {
  local target="$1" tmp TS i
  TS="$(date -u +%Y%m%d_%H%M%S)"
  mkdir -p "${DEPLOY_PATH}/backups/env"
  cp -a "${ENV_FILE}" "${DEPLOY_PATH}/backups/env/sedi-backend.env.webflag_pre_${TS}" || true
  chmod 600 "${DEPLOY_PATH}/backups/env/sedi-backend.env.webflag_pre_${TS}" || true
  s "env_backup" "sedi-backend.env.webflag_pre_${TS}"
  tmp="$(mktemp /tmp/sedi_env_upsert.XXXXXX)"; chmod 600 "${tmp}"
  if grep -Eq "^${FLAG}=" "${ENV_FILE}"; then
    awk -v k="${FLAG}" -v v="${target}" 'BEGIN{FS=OFS="="} $1==k{print k"="v; next} {print}' "${ENV_FILE}" > "${tmp}"
  else
    cat "${ENV_FILE}" > "${tmp}"; printf '%s=%s\n' "${FLAG}" "${target}" >> "${tmp}"
  fi
  install_env_file "${tmp}"
  [ "$(grep -E "^${FLAG}=" "${ENV_FILE}" | tail -n1)" = "${FLAG}=${target}" ] || { s "file_flag_write" "FAIL"; return 40; }
  s "file_flag_write" "PASS"
  cd "${DEPLOY_PATH}"
  SEDI_IMAGE_TAG="${IMAGE_SHA}" docker compose -f compose.production.yml up -d --no-deps --force-recreate sedi-backend
  for i in $(seq 1 30); do curl -fsS http://127.0.0.1:8000/healthz >/dev/null 2>&1 && break; sleep 2; done
  curl -fsS http://127.0.0.1:8000/healthz >/dev/null || { s "health_after" "FAIL"; return 20; }
  s "health_after" "PASS"
  require_identity
  [ "$(docker exec sedi-backend printenv "${FLAG}")" = "${target}" ] || { s "runtime_uptake" "FAIL"; return 41; }
  s "runtime_uptake" "PASS"
}
case "${PHASE}" in
  PREFLIGHT) require_identity; flag_state; s "phase_preflight" "PASS" ;;
  ACTIVATE) require_identity; set_flag_and_recreate "true"; flag_state; s "phase_activate" "PASS" ;;
  KILL_SWITCH) require_identity; set_flag_and_recreate "false"; flag_state; s "phase_kill_switch" "PASS" ;;
  *) echo "bad phase"; exit 2 ;;
esac
