/* Make Code module: evaluate Drive handoff before the master attempt lock.
 * The caller must supply SHA-256 of the exact (private queue) download URL.
 * This contract never publishes. Wire a datastore AddRecord overwrite=false
 * per-ticket claim after this gate, then episode-wide master claim and no replay.
 */
function driveReady(input) {
  const stop = reason => ({pass:"blocked",reason});
  const doc = v => {
    for (let i = 0; i < 2 && typeof v === "string"; i++) {
      try { v = JSON.parse(v); } catch (_) { return null; }
    }
    return v && typeof v === "object" && !Array.isArray(v) ? v : null;
  };
  const ep = String(input.episode ?? "");
  if (!/^EP\d{2,}$/.test(ep) || !Number.isSafeInteger(+ep.slice(2)) || +ep.slice(2) < 13 || ep !== "EP" + String(+ep.slice(2)).padStart(2,"0")) return stop("NOT_FUTURE_EPISODE");
  const previous = "EP" + String(+ep.slice(2) - 1).padStart(2, "0");
  const [owner, before, stage, handoff, qa, live, queue] =
    ["owner","predecessor","driveStage","handoff","qa","liveState","queue"].map(k => doc(input[k]));
  if (!owner || owner.enabled !== true || owner.project !== "Motion Blueprint Lab" || owner.release_owner !== "make"
      || owner.publisher !== 7091723 || owner.master !== 7035615 || owner.queue !== 201478
      || owner.provider !== "google_drive") return stop("NO_EXPLICIT_SINGLE_MAKE_OWNER");
  const sites = ["youtube","facebook","instagram","tiktok"];
  if (!before || before.episode !== previous || before.publication_state !== "complete"
      || !sites.every(s => before.platforms?.[s]?.status === "public_verified"
           && before.platforms[s].id && /^https:\/\//.test(before.platforms[s].url)
           && before.platforms[s].verified_at)) return stop("PREDECESSOR_NOT_COMPLETE");
  const now = new Date(String(input.checkedAt ?? ""));
  const slotText = String(handoff?.scheduled_slot ?? "");
  if (!/T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})$/.test(slotText)) return stop("RELEASE_SLOT_TIMEZONE_MISSING");
  const release = new Date(slotText);
  const earliest = new Date(String(handoff?.earliest_slot ?? ""));
  const previousVerified = Date.parse(before.verified_at ?? "");
  if (!Number.isFinite(+earliest) || !Number.isFinite(previousVerified) || +earliest <= previousVerified || +release < +earliest)
    return stop("RELEASE_BEFORE_EARLIEST_SLOT");
  if (!Number.isFinite(+now) || !Number.isFinite(+release) || +now < +release
      || +now - +release >= 20*60_000) return stop("NOT_WITHIN_APPROVED_SLOT");
  const tickParts = date => new Intl.DateTimeFormat("en-US",{timeZone:"Asia/Taipei",weekday:"short",hourCycle:"h23",hour:"numeric",minute:"numeric"})
    .formatToParts(date).reduce((a,x)=>(a[x.type]=x.value,a),{});
  const validTick = date => { const parts = tickParts(date); return ["Mon","Wed","Fri"].includes(parts.weekday) && +parts.hour===2 && +parts.minute===0 && date.getUTCSeconds()===0 && date.getUTCMilliseconds()===0; };
  if (!validTick(release) || !validTick(earliest))
    return stop("WRONG_RELEASE_CADENCE");
  const sha = String(qa?.source_sha256 ?? "");
  const key = String(qa?.publication_copy?.sourceKey ?? "");
  const bytes = qa?.actual_media?.bytes;
  if (!/^[a-f0-9]{64}$/.test(sha)||!(Number.isInteger(bytes)&&bytes>100000&&bytes<60000000)
      || qa?.episode!==ep || qa?.release_authorized!==true || qa?.published!==false
      || live?.episode!==ep || live?.latest_candidate?.sha256!==sha || live?.four_site_public_verified!==false
      || !key.startsWith("motionblueprintlab:"+ep+":") || key!=="motionblueprintlab:"+ep+":"+queue?.slug
      || !["final_real_pixel_caption_review","real_scene_visual_review","rights_and_creator_review","history_and_science_review",
            "complete_audio_video_review","originality_review"].every(k=>qa[k]==="passed"))
    return stop("EXACT_QA_OR_QUEUE_IDENTITY_MISMATCH");
  if (stage?.schema!=="motion-blueprint-lab-stage-v1"||stage?.episode!==ep
      || stage?.stage_state!=="private_exact_verified"||stage?.bytes!==bytes||stage?.source_sha256!==sha
      || handoff?.status!=="make_queue_ready_with_verified_download"||handoff?.provider!=="google_drive"
      || handoff?.episode!==ep||handoff?.source_sha256!==sha||handoff?.bytes!==bytes
      || handoff?.source_key!==key||!input.queueKey
      || String(handoff?.queue_key)!==String(input.queueKey)
      || String(live?.make_queue?.key)!==String(input.queueKey)
      || !/^[a-f0-9]{64}$/.test(handoff?.delivery_url_sha256 ?? "")
      || input.deliveryUrlSha256!==handoff.delivery_url_sha256)
    return stop("DRIVE_LINK_OR_SOURCE_MATCH_FAILED");
  if (queue?.status!=="ready_for_autopublish"||queue?.approval!=="approved"
      || !["licenseVerified","qualityVerified","uniqueVerified","originalityVerified"].every(k=>queue[k]==="verified")
      || input.sameEpisodeLockExists!==false || input.anySiteAttemptExists!==false ||
      input.accountGuardVerified!==true) return stop("DUPLICATE_OR_CHANNEL_GUARD_UNPROVEN");
  const direct=/^https:\/\/drive\.usercontent\.google\.com\/download\?([A-Za-z0-9_=&-]+)$/.exec(queue.outputUrl);
  if(!direct)return stop("INVALID_DIRECT_DRIVE_URL");
  const partsURL=Object.create(null);
  for(const pair of direct[1].split("&")){
    const m=/^(id|export|confirm|resourcekey)=([A-Za-z0-9_-]+)$/.exec(pair);
    if(!m||Object.prototype.hasOwnProperty.call(partsURL,m[1]))return stop("INVALID_DIRECT_DRIVE_URL");
    partsURL[m[1]]=m[2];
  }
  if(!/^[A-Za-z0-9_-]{12,160}$/.test(partsURL.id??"")||partsURL.export!=="download"||partsURL.confirm!=="t")return stop("INVALID_DIRECT_DRIVE_URL");
  const ticketFenceKey = "drive-ticket:motionblueprintlab:" + ep + ":" + (+release / 1000) + ":" + handoff.delivery_url_sha256;
  return {pass:"verified",episode:ep,sourceKey:key,ticket_fence_key:ticketFenceKey,ticket_fence_overwrite:false,
          ticket_fence_protocol:"mbl-drive-ticket-fence-v1",ticket_fence_kind:"dispatch",claim_key:"master:motionblueprintlab:"+ep,claim_overwrite:false,
          pending_state:"dispatch_intent_pending",no_master_replay:true};
}
function evaluatePreparedRelease(input, current = new Date()) {
const docs=["owner","predecessor","driveStage","handoff","qa","liveState"];
if(!docs.every(k=>Number(input[k+"Http"])===200))return {pass:"blocked",reason:"REQUIRED_TRUSTED_DOCUMENT_UNAVAILABLE"};
function parse(v){for(let i=0;i<2&&typeof v==="string";i++){try{v=JSON.parse(v)}catch{return null}}return v&&typeof v==="object"?v:null}
const handoff=parse(input.handoff), qa=parse(input.qa);
const guard=handoff?.account_preflight;
const dt=Date.parse(guard?.verified_at??"");
const accountGuardVerified=guard?.verified===true && guard?.tiktok?.id==="6af702a562b70b94b019ed62" && guard.tiktok.handle==="motionblueprintlab" && guard.tiktok.paused===false && dt<=+current && +current-dt<=20*60000;
const queue=Object.fromEntries(["slug","outputUrl","status","approval","licenseVerified","qualityVerified","uniqueVerified","originalityVerified"].map(k=>[k,String(input[k]??"")]));
// Site dedup is verified separately by downstream filters; the atomic master claim is required even when those lookups are clear.
const result=driveReady({...input,queue,checkedAt:current.toISOString(),accountGuardVerified,sameEpisodeLockExists:false,anySiteAttemptExists:handoff?.site_attempts_clear!==true});
if(result.pass!=="verified")return result;
const c=qa?.publication_copy;
if(!(/^[a-f0-9]{64}$/.test(c?.sha256??"")) || c.sha256!==handoff?.publication_copy_sha256 || typeof c.description!=="string" || !c.description.trim() || typeof c.title!=="string" || !c.title.startsWith(input.episode+" | ") || !/^https:\/\//.test(c.sourceUrl??"") || typeof c.sourceKey!=="string")return {pass:"blocked",reason:"EXACT_PUBLICATION_COPY_MISSING"};
return {...result,description:c.description,title:c.title,sourceUrl:c.sourceUrl};
}
if (typeof module !== "undefined" && module.exports) module.exports = Object.assign(evaluatePreparedRelease, { driveReady });