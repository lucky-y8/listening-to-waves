import {lang} from './i18n.js'
import {tr} from './team-i18n.js'
import {confirmAction,enhanceControls} from './controls.js'
import {icon} from './graphics.js'

// Mounted as one optional tab inside the existing dashboard. The outer shell owns auth and navigation.
export function mountTeam(host, initial={}, remember=()=>{}) {
const root=host.attachShadow({mode:'open'})
root.innerHTML=`<link rel="stylesheet" href="/enterprise.css">
  <div class="teamHead"><div id="project"></div><footer id="account"></footer></div>
  <nav aria-label="${tr('Project tools')}"></nav>
  <main><header><div><small id="scope"></small><h1>${tr('Team workspace')}</h1></div><div id="tools"></div></header>
    <section id="content" aria-live="polite">${tr('Loading…')}</section></main>
  <dialog class="modalFrame" aria-labelledby="title"></dialog><div id="message" role="status" hidden></div>`
const $=q=>root.querySelector(q), box=$('dialog'), main=$('#content')
const esc=x=>String(x??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]))
const roles={admin:tr('Organization admin'),lead:tr('Project lead'),agent:tr('Responder'),analyst:tr('Analyst'),viewer:tr('Viewer'),auditor:tr('Auditor')}
const providers={feishu:tr('Feishu'),dingtalk:tr('DingTalk'),wecom:tr('WeCom'),telegram:'Telegram',email:tr('Email'),ntfy:'ntfy',bark:'Bark',slack:'Slack'}
const sources={zhihu:tr('Zhihu'),douyin:tr('Douyin'),weibo:tr('Weibo'),xiaohongshu:tr('Xiaohongshu')}
const modes={urgent:tr('Instant notifications'),backup:tr('Backup notifications'),digest:tr('Scheduled digest')}
const kinds={daily:tr('Project daily report'),sync:tr('Personal monitor sync'),expiry:tr('Permission expiry'),collect:tr('Collection'),analysis:tr('Analysis'),notify:tr('Instant alert'),digest:tr('Scheduled digest'),test:tr('Test'),sla:tr('Deadline check'),window:tr('Trend sampling')}
const labels={open:tr('Unclaimed'),working:tr('In progress'),review:tr('In review'),closed:tr('Closed'),queued:tr('Queued'),running:tr('Running'),failed:tr('Failed'),sent:tr('Accepted by channel'),unknown:tr('Delivery unknown'),skipped:tr('No matches'),partial:tr('Partially complete'),done:tr('Done'),held:tr('Quarantined')}
const errors={comments_not_approved:tr('Get approval to use comments before importing them.'),comment_limit:tr('Monthly comment quota reached.'),independent_review:tr('Ask another authorized member to review this change.'),invalid_settings:tr('Check the required fields and their format.'),mfa_required:tr('Set up an authenticator and sign in again.'),invalid_code:tr('The verification code is invalid or expired.'),forbidden:tr('You do not have permission for this action.'),invalid_target:tr('Choose a responder or project lead.'),version_conflict:tr('This alert has changed. Refresh and try again.'),config_key_missing:tr('WAVES_CONFIG_KEY is missing on the server.'),source_not_approved:tr('Check the source approval, expiry date and collection frequency.'),test_required:tr('Send a test and check that the channel accepted it in the delivery log.'),invitation_invalid:tr('The invitation has expired, is invalid or belongs to a different email address.'),existing_account:tr('Sign in to your existing account and join from the project menu.'),item_limit:tr('Monthly post quota reached.'),approval_required:tr('Approval required.'),not_found:tr('Record unavailable or access revoked.'),project_paused:tr('Project paused.'),test_cooldown:tr('Try again in a minute.'),invalid_destination:tr('Check the channel credentials.'),invalid_state:tr('The status has changed. Refresh the page.'),busy:tr('Delivery in progress. Try again shortly.')}
const pages={
  home:['⌂',tr('Dashboard'),'admin lead agent analyst viewer'],watch:['◷',tr('Monitors'),'admin lead agent analyst'],
  items:['≡',tr('Posts & analysis'),'lead agent analyst'],alerts:['△',tr('Alerts'),'admin lead agent analyst'],
  reports:['▤',tr('Reports & exports'),'admin lead analyst'],jobs:['↗',tr('Delivery & jobs'),'admin lead auditor'],
  channels:['✉',tr('Channels'),'admin lead auditor'],permits:['◎',tr('Source permissions'),'admin lead auditor'],
  members:['♙',tr('Members'),'admin lead agent analyst'],usage:['◴',tr('Plan & usage'),'admin lead auditor'],audit:['⌕',tr('Audit log'),'admin lead auditor']}
let directory,project,tab=initial.tab||'home',seq=0,timeout,cache={},filter='',cursor='',offset=0,criteria={}
const role=(...keys)=>keys.includes(project?.role)
const token=()=>sessionStorage.getItem('waves.auth')
const pid=()=>project?.id
const key=()=>crypto.randomUUID()
const at=s=>s?new Date(s*1000).toLocaleString(lang,{timeZone:project?.timezone||'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'—'
const button=(op,label,id='',cls='')=>`<button type="button" data-op="${op}" data-id="${esc(id)}" class="${cls}">${esc(label)}</button>`
const primary=(op,label,id)=>button(op,label,id,'primary')
const tag=(name,bad=false)=>`<span class="pill ${bad?'red':''}">${esc(name)}</span>`
const input=(name,label,value='',attrs='')=>`<label>${label}<input name="${name}" value="${esc(value)}" ${attrs}></label>`
const check=(name,label,v=false)=>`<label><input type="checkbox" name="${name}" ${v?'checked':''}> ${label}</label>`
const select=(name,label,choices,v='',filterLabel='')=>{
  const entries=Object.entries(choices)
  // Keep the reset option first even when levels have numeric keys.
  if(filterLabel) entries.unshift(['',filterLabel])
  const options=entries.map(([id,s])=>
    `<option value="${esc(id)}" ${String(v)===id?'selected':''}>${esc(s)}</option>`).join('')
  const attrs=filterLabel ? `data-filter="${name}" aria-label="${filterLabel}"`
    : name==='project' ? `aria-label="${tr('Switch project')}"` : ''
  const field=`<select name="${name}" ${attrs}>${options}</select>`
  return label?`<label>${label}${field}</label>`:field
}
const empty=(s,action='')=>`<article class="empty"><img src="/wave.svg" alt=""><h2>${s}</h2>${action}</article>`
const table=(heads,rows)=>rows.length?`<div class="scroll"><table><thead><tr>${heads.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${rows.map(row=>'<tr>'+row.map((v,i)=>'<td data-field="'+esc(heads[i])+'">'+v+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`:empty(tr('No matching records'))
const panel=(title,s)=>`<article class="panel"><h2>${esc(title)}</h2>${s}</article>`
const json=x=>`<pre>${esc(JSON.stringify(x,null,2))}</pre>`
const split=s=>s.split(/[,，]/).map(x=>x.trim()).filter(Boolean)
function flash(s){
  if(box.open){box.querySelector('[role=status]').textContent=s;return}
  $('#message').textContent=s;$('#message').hidden=false;clearTimeout(timeout)
  timeout=setTimeout(()=>$('#message').hidden=true,5000)
}
function fail(e){flash(errors[e.message]||e.message||tr('Action failed'))}
function login(){
  sessionStorage.removeItem('waves.auth')
  location.reload()
}
async function request(path,body,method=body===undefined?'GET':'POST',headers={},blob=false){
  const url='/api/v2'+(path.startsWith('!')?path.slice(1):'/projects/'+pid()+path)
  const res=await fetch(url,{method,cache:'no-store',headers:{'Content-Type':'application/json',...(token()?{Authorization:'Bearer '+token()}:{}),...headers},body:JSON.stringify(body)})
  if(res.status===401){login();throw Error(tr('Sign in again'))}
  if(!res.ok){const err=await res.json().catch(()=>({}));throw Error(typeof err.detail==='string'?err.detail:tr('Check your entries and try again.'))}
  return blob?res.blob():res.json()
}
function modal(title,html,save,label=tr('Save')){
  box.innerHTML=`<header class="modalHead"><h2 id="title">${esc(title)}</h2>${button('close',tr('Close'))}</header>
    <form class="modalBody">${html}<p role="status" class="red"></p>${save?`<button class="primary">${label}</button>`:''}</form>`
  enhanceControls(box)
  if(!box.open){
    box.showModal()
    // Page selectors cannot see an open dialog inside this shadow root.
    host.setAttribute('data-modal-open','')
  }
  const f=box.querySelector('form')
  f.onsubmit=async e=>{
    e.preventDefault()
    if(!save)return
    const submit=f.querySelector('button:not([type=button])')
    submit.disabled=true
    try{
      const data=Object.fromEntries(new FormData(f))
      for(const el of f.elements){
        if(el.type==='number')data[el.name]=Number(el.value)
        if(el.type==='checkbox')data[el.name]=el.checked
      }
      const stay=await save(data)
      if(!stay&&box.querySelector('form')===f){box.close();await render();flash(tr('Saved'))}
    }catch(e){fail(e)}finally{submit.disabled=false}
  }
}
box.addEventListener('close',()=>{
  if(box.open)return
  host.removeAttribute('data-modal-open')
  box.replaceChildren()
})
async function start(prefer){
  if(!token())return login()
  directory=await request('!/projects')
  const hash=prefer||initial.project, aid=initial.case
  initial={}
  project=directory.projects.find(x=>x.id===(prefer||hash))||directory.projects[0]
  $('#account').innerHTML=button('new',tr('Create or join a project'))+(!directory.mfa?button('mfa',tr('Set up authenticator')):'')+button('logout',tr('Sign out everywhere'))
  if(!project){
    $('nav').replaceChildren();$('#project').replaceChildren();$('#tools').replaceChildren();$('#scope').textContent=''
    main.innerHTML=empty(tr('You have not joined a project yet'),primary('new',tr('Create or join a project')))
    return
  }
  if(hash===project.id&&aid&&/^[a-f0-9]{32}$/.test(aid))tab='alerts'
  if(host.isConnected)history.replaceState(null,'','#team/'+pid())
  $('#project').innerHTML=select('project','',Object.fromEntries(directory.projects.map(x=>[x.id,x.company+' · '+x.name])),pid())+`<small>${roles[project.role]} · ${project.active?tr('Active'):tr('Paused')}</small>`
  enhanceControls($('#project'))
  if(!pages[tab]?.[2].split(' ').includes(project.role)||!project.active)tab=role('auditor')?'audit':!project.active&&role('admin','lead')?'usage':'home'
  await render()
  if(hash===pid()&&aid&&tab==='alerts'&&/^[a-f0-9]{32}$/.test(aid))await openCase(aid)

}
function newProject(){
  modal(tr('Manage projects'),select('mode',tr('Action'),{join:tr('Join with an invitation code'),...(directory.can_create?{create:tr('Create an organization and its first project')}:{}),...(project?.owner?{add:tr('Add a project to this organization')}:{})})+'<div id="workspaceFields"></div>',async d=>{
    const result=d.mode==='join'?await request('!/invitations/accept',{code:d.code}):await request('!/projects',{name:d.name,company:d.company,timezone:d.timezone,tenant_id:d.mode==='add'?project.tenant_id:null})
    box.close();tab='home';await start(result.id);return true
  },tr('Confirm'))
  const mode=box.querySelector('[name=mode]')
  mode.onchange=()=>$('#workspaceFields').innerHTML=mode.value==='join'?input('code',tr('One-time invitation code'),'','required'):(mode.value==='create'?input('company',tr('Organization name'),'','required'):'')+input('name',tr('Project name'),'','required')+input('timezone',tr('Project time zone'),'Asia/Shanghai','required')
  mode.onchange()
}
function metrics(s){
  const tiles=[[tr('Unique posts'),s.total],[tr('Negative share'),s.negative_ratio==null?'—':(s.negative_ratio*100).toFixed(1)+'%'],[tr('Urgent signals'),s.critical],[tr('Unclaimed alerts'),s.queue],[tr('Overdue claims'),s.overdue]]
  const max=Math.max(1,...s.trend.map(x=>x.count))
  return '<div class="cards">'+tiles.map(([k,n],i)=>`<article><small>${k}</small><b class="${i>1&&n?'red':''}">${n}</b></article>`).join('')+'</div>'+
    panel(tr('Mention trend'),`<div class="chart">${s.trend.map(x=>`<div><small>${x.count}</small><i style="height:${Math.round(x.count/max*135)}px"></i><small>${x.date.slice(5)}</small></div>`).join('')}</div><p>${tr('Matches')} ${s.hits} · ${tr('Events')} ${s.events} · ${tr('Historical import')} ${s.historical} · ${tr('Previous period')} ${s.prior} · ${tr('Rule fallbacks')} ${s.fallback} · ${tr('Failed or unknown jobs')} ${s.failures} · ${tr('Late claims')} ${s.missed_claims}</p>`)+
    panel(tr('Source breakdown'),Object.entries(s.sources).map(([k,v])=>tag(sources[k]+' '+v)).join(' ')||`<p>${tr('No data to display. Check source permissions and collection status.')}</p>`)
}
function caseTable(rows,members){
  return table([tr('Risk'),tr('Alert'),tr('Team'),tr('Status'),tr('Owner'),tr('Claim by'),''],rows.map(r=>[tag('L'+r.risk,r.risk===3),esc(r.id.slice(0,8))+' · '+({risk:tr('Risk signal'),spike:tr('Volume spike'),outage:tr('Source outage')}[r.kind]||''),esc(r.team),labels[r.status],esc(members[r.owner]||(r.owner?`${tr('Former member')} `+r.owner:tr('Unclaimed'))),at(r.deadline)+(r.overdue?' '+tag(tr('Late'),true):''),button('case',tr('View'),r.id)]))
}
async function page(view,data){
  const manager=role('admin','lead'), admin=role('admin')
  if(view==='home'){
    const s=await request('/overview')
    let html=metrics(s)
    if(!role('viewer')){
      const rows=(await request('/alerts?limit=6')).rows
      const watches=await request('/monitors')
      const warnings=watches.flatMap(w=>Object.entries(w.health).filter(([k,x])=>x.partial||x.status!=='ok').map(([k,x])=>`${w.spec.keyword} · ${sources[k]||k} · ${x.status==='ok'?tr('Results may be incomplete'):x.status}`))
      if(warnings.length)html=panel(tr('Coverage notes'),warnings.map(x=>'<p>'+esc(x)+'</p>').join(''))+html
      if(!watches.length&&manager)html=panel(tr('Start monitoring'),`<p>${tr('Invite another admin or project lead to review source permissions. Then create a monitor and import approved content.')}</p><div class="actions">`+button('nav',tr('Members'),'members')+button('nav',tr('Source permissions'),'permits')+button('nav',tr('Monitors'),'watch')+'</div>')+html
      html+=panel(tr('Pending alerts'),rows.length?caseTable(rows,Object.fromEntries((await request('/members')).map(x=>[x.id,x.name]))):`<p>${tr('No pending alerts')}</p>`)
    }
    return html
  }
  if(view==='alerts'){
    const rows=await request('/alerts?'+new URLSearchParams({status:filter,cursor,...criteria}))
    const users=Object.fromEntries((await request('/members')).map(x=>[x.id,x.name]))
    const states={mine:tr('My queue'),open:tr('Unclaimed'),soon:tr('Due soon'),overdue:tr('Overdue'),working:tr('In progress'),review:tr('In review'),closed:tr('Closed')}
    const extra=[criteria.team,criteria.language].filter(Boolean).length
    const toolbar='<div class="filters">'+
      select('filter','',states,filter,tr('All tasks'))+
      select('source','',sources,criteria.source,tr('All platforms'))+
      select('sentiment','',{positive:tr('Positive'),negative:tr('Negative'),neutral:tr('Neutral')},criteria.sentiment,tr('All sentiments'))+
      select('risk','',{1:tr('L1 Dissatisfaction'),2:tr('L2 Complaint'),3:tr('L3 Urgent')},criteria.risk,tr('All levels'))+
      button('criteria',tr('More filters')+(extra?' · '+extra:''),'',extra?'filtered':'')+
      (filter||Object.keys(criteria).length?`<button type="button" data-op="clearFilters" class="plain" aria-label="${tr('Clear filters')}" title="${tr('Clear filters')}">${icon('close',16)}</button>`:'')+
      '</div>'
    const pager=(cursor?button('more',tr('First page')):'')+(rows.cursor?button('more',tr('Next page'),rows.cursor):'')
    return toolbar+panel(tr('Sort by claim deadline'),caseTable(rows.rows,users))+(pager?'<div class="actions">'+pager+'</div>':'')
  }
  if(view==='watch'){
    const rows=data.watches=await request('/monitors')
    return (manager?'<div>'+primary('watch',tr('New monitor'))+'</div>':'')+(rows.map(w=>panel(w.spec.keyword,`<p>${esc(w.spec.team)} · v${w.version} · L${w.spec.threshold} ${tr('and above')} · ${w.spec.sources.map(x=>sources[x]).join(' / ')} · ${w.spec.linked?tr('Synced from personal monitor'):w.enabled?`${tr('Next run')} `+at(w.due):tr('Manual')}</p><div class="actions">${manager&&!w.spec.linked?button('watch',tr('Edit'),w.id)+button('run',tr('Collect now'),w.id):''}${!role('agent')&&!w.spec.linked?button('import',tr('Import posts'),w.id):''}</div><details><summary>${tr('Collection results and coverage gaps')}</summary>${json(w.health)}</details>`)).join('')||empty(tr('No monitors yet')))
  }
  if(view==='items'){
    const rows=data.items=await request('/items?offset='+offset)
    return '<div class="actions">'+(offset?button('prevItems',tr('Previous page')):'')+(rows.length===50?button('nextItems',tr('Next page')):'')+'</div>'+rows.map(r=>panel(sources[r.source]+' · '+at(r.created),`<div>${tag('L'+r.risk,r.risk===3)} ${tag(r.sentiment)} ${tag(r.analysis?.method||tr('Restricted'))} ${r.historical?tag(tr('Historical import')):''}</div><div class="wrap">${esc(r.text||tr('Source permissions prevent displaying this post.'))}</div><div class="actions">${r.url?`<a href="${esc(r.url)}" rel="noreferrer noopener" target="_blank">${tr('View source')}</a>`:''}${r.discussion?button('discussion',tr('Comments · L')+r.discussion_risk,r.id):''}${r.text&&!role('agent')?button('review',tr('Correct analysis'),r.id)+button('recheck',tr('Reanalyze'),r.id):''}${role('lead')?button('group',tr('Regroup'),r.id)+button('erase',tr('Remove'),r.id,'danger'):''}</div><details><summary>${tr('IDs and analysis details')}</summary>${json(r)}</details>`)).join('')+(rows.length?'':empty(tr('No posts available')))
  }
  if(view==='members'){
    const rows=await request('/members')
    return panel(tr('Project members'),(admin?'<div>'+primary('invite',tr('Invite member'))+'</div>':'')+table([tr('Account'),tr('Role'),tr('Status'),''],rows.map(m=>[esc(m.name),roles[m.role],m.active?tr('OK'):tr('Disabled'),admin&&m.id!==directory.user?button('remove',tr('Remove'),m.id,'danger'):''])))
  }
  if(view==='permits'){
    const rows=await request('/permits')
    return (admin?'<div>'+primary('grant',tr('Add permission'))+'</div>':'')+panel(tr('Permission register'),table([tr('Source'),tr('Authorization'),tr('Valid until'),tr('Status'),tr('Action')],rows.map(g=>[sources[g.source],esc(g.policy.evidence),at(g.expires),tag(g.expires<=Date.now()/1000?tr('Expired'):g.approver?tr('Approved'):tr('In review')),manager?(!g.approver&&g.author!==directory.user?button('approveGrant',tr('Approve'),g.id):'')+button('revoke',tr('Revoke'),g.id,'danger'):''])))+rows.map(g=>'<details><summary>'+sources[g.source]+` · ${tr('Permitted uses')}</summary>`+json(g.policy)+'</details>').join('')
  }
  if(view==='channels'){
    const rows=await request('/destinations')
    return (admin?'<div>'+primary('channel',tr('Add destination'))+'</div>':'')+panel(tr('Destinations'),`<p>${tr('Another project lead or admin must verify and approve the destination. After a test, the approver must confirm receipt. Group messages contain redacted data only.')}</p>`+table([tr('Name'),tr('Channel'),tr('Purpose'),tr('Status'),tr('Action')],rows.map(d=>[esc(d.name),providers[d.provider],modes[d.policy.mode],d.enabled?tr('Active'):d.approver?tr('Awaiting confirmation'):tr('Inactive'),manager?(!d.approver&&d.author!==directory.user?button('approveDest',tr('Approve'),d.id):'')+(d.approver?button('testDest',tr('Test'),d.id):'')+(d.approver===directory.user&&!d.enabled?button('verifyDest',tr('Confirm receipt'),d.id):'')+button('disableDest',tr('Disable'),d.id,'danger'):''])))
  }
  if(view==='jobs'){
    const rows=await request('/jobs')
    return panel(tr('Latest 100 jobs'),table([tr('Job'),tr('Status'),tr('Time'),tr('Attempts'),''],rows.map(j=>[kinds[j.kind]||esc(j.kind),tag(labels[j.state]||j.state,['unknown','failed'].includes(j.state)),at(j.created),j.attempt,button('job',tr('Details'),j.id)])))
  }
  if(view==='audit'){
    const rows=await request('/audit')
    return panel(tr('Latest 200 actions'),rows.map(r=>`<details><summary>${at(r.created)} · ${esc(r.verb)} · ${r.actor?`${tr('Member')} `+r.actor:tr('System')}</summary>${json(r)}</details>`).join('')||`<p>${tr('No records yet')}</p>`)
  }
  if(view==='usage'){
    const u=data.usage=await request('/usage')
    const kinds={items:tr('Unique posts'),comments:tr('Comments'),models:tr('Model calls'),requests:tr('Platform requests')}
    const h=u.health
    const states={idle:tr('Awaiting first run'),ok:tr('OK'),overdue:tr('Collection overdue'),authorization_expired:tr('Permission expired'),denied:tr('Access denied'),quota:tr('Rate limited'),invalid_data:tr('Invalid response'),network_error:tr('Network error'),unconfigured:tr('Not configured'),platform_error:tr('Platform error'),cli_error:tr('Command failed')}
    const sourceRows=h.sources.map(r=>[esc(r.keyword),sources[r.source],tag(states[r.status]||r.status,r.status!=='ok'&&r.status!=='idle'),
      r.last_ok?at(r.last_ok):'—',r.partial?tr('Partial'):'—',r.failures])
    const prices=u.costs.millifen
    const amount=n=>'¥'+(n/100000).toLocaleString(lang,{maximumFractionDigits:5})
    return panel(u.period+' · '+u.contract.plan+` · ${tr('Project usage')}`,
      table([tr('Type'),tr('Usage'),tr('Monthly limit'),tr('Estimated cost'),tr('Unpriced usage')],Object.entries(kinds).map(([k,n])=>[n,
        (u.usage[k]||0)+(u.warnings.includes(k)?' '+tag(tr('Near limit'),true):''),u.contract[k],
        prices[k]==null?'—':amount(prices[k]),u.costs.unpriced[k]||'—']))+
      `<p>${tr('Monthly fee')} ${amount((u.contract.fee_cents||0)*1000)} · ${tr('Priced usage')} ${amount(Object.values(prices).reduce((a,b)=>a+b,0))} · ${tr('Based on rates at the time of use.')}</p>
      <div class="actions">${admin?button('contract',tr('Edit contract'))+button('statement',tr('Finalize monthly bill')):''}${manager?button('calendar',tr('On-call hours')):''}</div>`)+
      panel(tr('Collection & service status'),tag(h.scheduler?tr('Scheduler on'):tr('Scheduler off'),!h.scheduler)+`<p>${tr('Jobs in the last 24 hours')} · `+
        (Object.entries(h.jobs_24h).map(([k,v])=>esc(labels[k]||k)+' '+v).join(' / ')||tr('None yet'))+'</p>'+
        (sourceRows.length?table([tr('Job'),tr('Source'),tr('Status'),tr('Last success'),tr('Coverage'),tr('Consecutive failures')],sourceRows):`<p>${tr('No independent monitors. Check personal monitors in their own workspaces.')}</p>`))+
      panel(tr('Contract & schedule'),`<details><summary>${tr('View details')}</summary>`+json(u)+'</details>')
  }
  if(view==='reports'){
    const reports=await request('/reports')
    const rows=reports.filter(r=>!r.internal)
    const daily=reports.filter(r=>r.internal).map(r=>{
      const s=r.stats
      const links=s.attention.map(id=>button('case',`${tr('Open')} `+id.slice(0,8),id)).join(' ')
      return panel(r.purpose.replace(/ 项目日报$/,' '+tr('Project daily report')),`<p>${tr('As of')} `+at(s.as_of)+` · ${tr('Internal metrics · Collection gaps')} `+s.collection_gaps+` · ${tr('Rule versions')} `+esc(s.rules.join(tr(', '))||tr('None'))+'</p>'+
        metrics(s)+'<p>'+(s.total?tr('Up to five open urgent alerts, ordered by claim deadline.'):tr('No eligible posts on this day. Negative share is unavailable.'))+'</p>'+links)
    }).join('')
    return (daily||`<p>${tr('Daily reports cover the previous day and run at 09:00 in the project time zone, starting the day after creation.')}</p>`)+(!admin?'<div>'+primary('report',tr('Request export'))+'</div>':'')+panel(tr('Redacted reports'),`<p>${tr('Only approved fields are exported. Snapshots expire after 24 hours. Once approved, the requester can download up to three times.')}</p>`+table([tr('Purpose'),tr('Generated'),tr('Posts'),tr('Status'),tr('Action')],rows.map(r=>[esc(r.purpose),at(r.created),r.rows,r.approver?tr('Approved'):tr('Awaiting approval'),!r.approver&&manager&&r.author!==directory.user?button('approveReport',tr('Approve'),r.id):r.approver&&r.author===directory.user?button('download',tr('Download CSV'),r.id):''])))+rows.map(r=>panel(r.purpose,metrics(r.stats))).join('')
  }
}
async function render(){
  if(!project)return
  remember(pid(),tab)
  const n=++seq, data={}
  $('nav').innerHTML=Object.entries(pages).filter(([,p])=>p[2].split(' ').includes(project.role)).map(([k,p])=>`<button data-op="nav" data-id="${k}" aria-current="${k===tab}"><span>${p[0]}</span>${p[1]}</button>`).join('')
  $('h1').textContent=pages[tab][1]
  $('#scope').textContent=project.company+' / '+project.name+' · '+project.timezone+(tab==='home'?` · ${tr('Last 7 days')}`:'')
  $('#tools').innerHTML=button('refresh',tr('Refresh'))+(['reports','home'].includes(tab)?button('print',tr('Print')):'')
  main.innerHTML=`<p>${tr('Loading…')}</p>`
  try{
    const html=await page(tab,data)
    if(n===seq){main.innerHTML=html;enhanceControls(main);cache=data}
  }catch(e){if(n===seq)main.innerHTML=empty(esc(errors[e.message]||e.message))}
}
async function openCase(id){
  const row=await request('/alerts/'+id)
  const users=await request('/members')
  const actions={open:{claim:tr('Claim'),...(role('lead')?{assign:tr('Assign')}:{})},
    working:row.owner===directory.user?{update:tr('Update progress'),submit:tr('Submit for review'),transfer:tr('Hand off')}:row.nominee===directory.user?{accept:tr('Accept handoff')}:{},
    review:role('lead')?{close:tr('Review and close'),return:tr('Send back')}:{},
    closed:role('lead')?{reopen:tr('Reopen')}:{}}
  const can=role('lead','agent'), choices=can?actions[row.status]:{}
  const html=`<p>${tag('L'+row.risk,row.risk===3)} ${labels[row.status]} · ${esc(row.team)} · ${tr('Cycle')} ${row.cycle}</p>
  <p>${tr('Owner')} ${esc(users.find(u=>u.id===row.owner)?.name||tr('Unclaimed'))} · ${tr('Claim by')} ${at(row.deadline)} · ${tr('Update by')} ${at(row.follow_due)}</p>
  ${row.items.map(x=>`<article><small>${sources[x.source]} · ${at(x.created)}</small><div class="wrap">${esc(x.text||tr('Restricted post'))}</div><small>${tr('Evidence ID')} ${x.id}</small></article>`).join('')}
  <details><summary>${tr('Timeline')} · ${row.timeline.length}</summary>${row.timeline.map(x=>`<p>${at(x.created)} · ${esc(x.verb)} · ${esc(x.detail.note)}</p>`).join('')}</details>`
  if(!can)return modal(tr('Alert details'),html)
  const opKey=key()
  modal(tr('Alert details'),html+select('action',tr('Action'),{...choices,read:tr('Mark as read only')})+'<div id="decision"></div>',async d=>{
    if(d.target)d.target=Number(d.target)
    await request('/alerts/'+id+'/actions',d,'POST',{'If-Match':'"'+row.version+'"','Idempotency-Key':opKey})
  },tr('Confirm action'))
  const act=box.querySelector('[name=action]')
  act.onchange=()=>{
    const fields=$('#decision')
    fields.innerHTML=(['assign','transfer'].includes(act.value)?
      select('target',tr('Assign to'),Object.fromEntries(users.filter(m=>['agent','lead'].includes(m.role)&&m.active).map(m=>[m.id,m.name]))):'')+
      (act.value==='submit'?select('outcome',tr('Outcome'),{resolved:tr('Resolved'),false_positive:tr('False positive'),merged:tr('Merged')})+input('evidence',tr('Evidence or ticket ID'),'','required'):'')+
      (!['claim','read','accept','assign'].includes(act.value)?input('note',tr('Notes (omit personal information)'),'','required'):'')
    enhanceControls(fields)
  }
  act.onchange()
}
const until=()=>new Date(Date.now()+30*86400000).toISOString().slice(0,10)
const asStamp=v=>Math.floor(Date.parse(v+'T00:00:00Z')/1000)
function watch(id){
  const s=cache.watches.find(w=>w.id===id)?.spec||{}
  const fields=input('keyword',tr('Primary keyword'),s.keyword,'required')+check('exact_match',tr('Match keywords and qualifiers exactly'),s.exact_match)+input('alternatives',tr('Alternative keywords (comma-separated)'),s.alternatives?.join(tr(', ')))+input('required',tr('Must include all'),s.required?.join(tr(', ')))+input('excluded',tr('Exclude'),s.excluded?.join(tr(', ')))+
    '<div class="actions">'+Object.entries(sources).map(([k,n])=>check(k,`<img src="/platforms/${k}.png" width="20" height="20" alt="" style="vertical-align:middle"> ${n}`,(s.sources||['zhihu']).includes(k))).join('')+'</div>'+
    input('team',tr('Team'),s.team||tr('On-call team'),'required')+'<div class="cols">'+input('interval_minutes',tr('Interval (minutes)'),s.interval_minutes||60,'type=number min=15 max=1440')+input('pages',tr('Max Douyin pages'),s.pages||1,'type=number min=1 max=5')+'</div>'+
    select('threshold',tr('Alert threshold'),{1:tr('L1 Dissatisfaction'),2:tr('L2 Complaint'),3:tr('L3 Urgent')},s.threshold||2)+check('spike',tr('Detect volume spikes'),s.spike)+check('enabled',tr('Schedule collection'),s.enabled)+button('preview',tr('Check permissions and estimated requests'))
  const spec=d=>{
    d.sources=Object.keys(sources).filter(k=>d[k]);Object.keys(sources).forEach(k=>delete d[k])
    for(const a of ['alternatives','required','excluded'])d[a]=split(d[a])
    d.threshold=+d.threshold
    return d
  }
  modal(id?tr('Edit monitor'):tr('New monitor'),fields,async d=>{await request('/monitors'+(id?'/'+id:''),spec(d),id?'PUT':'POST')})
  box.querySelector('[data-op=preview]').onclick=async()=>{
    try{
      const o=Object.fromEntries(new FormData(box.querySelector('form')))
      const r=await request('/monitors/preview',{spec:spec(o)})
      flash(`${tr('Up to')} `+r.max_daily_queries+` ${tr('queries per day. Check sources')} `+(r.missing.map(x=>sources[x]).join(tr(', '))||tr('None')))
    }catch(e){fail(e)}
  }
}
function grant(){
  modal(tr('Register permission'),select('source',tr('Source'),sources)+input('evidence',tr('Authorization reference or approval record'),'','required')+'<div class="cols">'+input('expires',tr('Expires at midnight UTC'),until(),'type=date required')+input('days',tr('Retention (days)'),30,'type=number min=1 max=365')+'</div>'+
    check('ingest',tr('Allow authorized imports'),true)+check('comments',tr('Allow comment imports and analysis. Revoking this deletes the project comments for this source.'))+check('collect',tr('Allow platform search'))+'<div id="credentials"></div>'+check('display',tr('Allow displaying posts'))+check('notify',tr('Allow redacted notifications'))+check('export',tr('Allow metrics and ID export'))+select('model',tr('Approved analysis method'),{rules:tr('Rules'),ollama:'Ollama',deepseek:tr('DeepSeek (external)')})+check('semantic',tr('Allow sharing with an embedding model'))+`<p>${tr('Editing suspends the current permission until another reviewer approves it. Earlier reports become invalid.')}</p>`,async d=>{
    if(d.collect)d.credentials={[d.source]:d.source==='douyin'?{device_id:d.device,token:d.secret}:d.secret}
    const s=d.source
    delete d.source;delete d.device;delete d.secret
    d.expires=asStamp(d.expires)
    await request('/permits/'+s,d,'PUT')
  })
  const f=box.querySelector('form')
  f.onchange=({target})=>{
    if(['source','collect'].includes(target.name))$('#credentials').innerHTML=f.elements.collect.checked?input('secret',tr('Project key or token'),'','type=password required autocomplete=off')+(f.elements.source.value==='douyin'?input('device',tr('Device ID'),'','required'):''):''
  }
}
function channel(){
  modal(tr('Add destination'),input('name',tr('Destination name'),'','required')+select('provider',tr('Channel'),providers)+'<div id="credentials"></div>'+select('mode',tr('Purpose'),modes)+input('minimum',tr('Minimum risk'),3,'type=number min=0 max=3')+input('team',tr('Team (leave blank for digests)'))+input('at',tr('Daily digest time'),'09:00','type=time required')+input('interval',tr('Digest interval in minutes (0 for daily)'),0,'type=number min=0 max=1440')+check('always',tr('Allow instant delivery outside on-call hours'))+input('approval',tr('Approval for recipients and data sharing'),'','required'),async d=>{
    d.credentials={}
    for(const k of root.querySelectorAll('#credentials input')){
      if(k.value)d.credentials[k.name]=k.value
      delete d[k.name]
    }
    await request('/destinations',d)
  })
  const source=box.querySelector('[name=provider]')
  source.onchange=()=>{
    const fields={feishu:['webhook','secret'],dingtalk:['webhook','secret'],email:['recipient'],telegram:['token','chat_id'],bark:['device_key'],ntfy:['topic','token']}
    $('#credentials').innerHTML=(fields[source.value]||['webhook']).map(k=>input(k,k+(k==='secret'?tr(' (optional)'):''),'','type=password autocomplete=off '+(k==='secret'?'':'required'))).join('')
  }
  source.onchange()
}
async function action(op,id){
  if(op==='close'){box.close();if(!token())location.href='/';return}
  if(op==='nav'){tab=id;criteria={};filter=cursor='';offset=0;return render()}

  if(op==='logout'){await request('!/account/logout',{});sessionStorage.removeItem('waves.auth');return location.replace('/')}
  if(op==='new')return newProject()
  if(op==='print')return print()
  if(op==='refresh'){main.replaceChildren();return start(pid())}
  if(op==='more'){cursor=id;return render()}
  if(op==='prevItems'||op==='nextItems'){offset+=op==='prevItems'?-50:50;return render()}
  if(op==='case')return openCase(id)
  if(op==='clearFilters'){criteria={};filter=cursor='';return render()}
  if(op==='criteria')return modal(tr('Filter alerts'),input('team',tr('Team'),criteria.team)+input('language',tr('Language code'),criteria.language),async d=>{
    for(const [k,v] of Object.entries(d)){
      if(v.trim())criteria[k]=v.trim()
      else delete criteria[k]
    }
    cursor=''
  },tr('Apply filters'))
  if(op==='watch')return watch(id)
  if(op==='grant')return grant()
  if(op==='channel')return channel()
  if(op==='mfa'){
    const info=await request('!/account/enroll',{})
    return modal(tr('Set up authenticator'),`<p>${tr('Add this key to your authenticator. Keep it private and avoid screenshots. After submitting, wait for the next code to sign in.')}</p><pre>`+esc(info.secret)+'</pre>'+input('code',tr('Six-digit code'),'','required maxlength=6'),async d=>{
      await request('!/account/confirm',{...d,challenge:info.challenge});login();return true
    })
  }
  if(op==='invite')return modal(tr('Invite member'),input('email',tr('Member email'),'','type=email required')+select('role',tr('Role'),roles,'agent'),async d=>{
    const r=await request('/invitations',d)
    modal(tr('One-time invitation code'),`<p>${tr('Share the code privately with the invitee. It expires in 24 hours. New users can register on the sign-in page. Existing users can join from the team workspace.')}</p><pre>`+esc(r.code)+'</pre>')
    return true
  })
  if(op==='import')return modal(tr('Import authorized posts'),`<p>${tr('Check source permissions first. Each batch accepts 1 to 30 JSON records.')}</p><textarea name="posts" required placeholder="${tr('Paste a JSON array')}"></textarea>`+check('historical',tr('Historical import without cases or notifications'),true)+`<details><summary>${tr('View format')}</summary>`+json([{source:'zhihu',external_id:'Z-1001',text:tr('Enter the authorized post text')}])+'</details>',async d=>{
    const res=await request('/monitors/'+id+'/import?historical='+d.historical,JSON.parse(d.posts))
    modal(tr('Import results'),json(res));return true
  },tr('Confirm import'))
  if(op==='discussion'){
    const [key,start]=id.split('/')
    const n=Number(start||0)
    const {items,more}=await request('/items/'+key+'/comments?offset='+n)
    return modal(tr('Comments by risk'),table([tr('Content'),tr('Sentiment'),tr('Level'),tr('Likes')],items.map(r=>[
      (r.parent_id?'↳ ':'')+esc(r.body),{negative:tr('Negative'),positive:tr('Positive'),neutral:tr('Neutral')}[r.sentiment],tag('L'+r.risk,r.risk===3),r.likes??'—']))+
      (n?button('discussion',tr('Previous page'),key+'/'+(n-50)):'')+(more?button('discussion',tr('Next page'),key+'/'+(n+50)):''))
  }
  if(op==='review'){
    const r=cache.items.find(x=>x.id===id)
    return modal(tr('Correct analysis'),input('risk',tr('Level'),r.risk,'type=number min=0 max=3')+select('sentiment',tr('Sentiment'),{positive:tr('Positive'),negative:tr('Negative'),neutral:tr('Neutral')},r.sentiment)+select('topic',tr('Topic'),{product:tr('Product'),service:tr('Service'),safety:tr('Safety'),price:tr('Price'),other:tr('Other')},r.topic)+input('reason',tr('Reason'),'','required'),async d=>{await request('/items/'+id+'/review',d)})
  }
  if(op==='group')return modal(tr('Regroup events'),input('target',tr('Target post ID (leave blank to split)'))+input('reason',tr('Verification evidence'),'','required'),async d=>{await request('/items/'+id+'/group',{...d,target:d.target||null})})
  if(op==='calendar'){
    const val=cache.usage.calendar
    return modal(tr('On-call hours'),`<p>${tr('Matching start and end times mean 24-hour coverage. Other shifts must span at least an hour within the same day. Changes apply to new response cycles only.')}</p>`+input('start',tr('Start'),val.start||'00:00','type=time')+input('end',tr('End'),val.end||'00:00','type=time')+input('days',tr('Days (1 for Monday through 7 for Sunday)'),(val.days||[1,2,3,4,5,6,7]).join(',')),async d=>{await request('/calendar',{...d,days:split(d.days).map(Number)},'PUT')})
  }
  if(op==='contract'){
    const u=cache.usage.contract
    const plans={basic:[5,5,10000,10000,0,10000],professional:[20,30,100000,200000,10000,50000],enterprise:[100,100,500000,1000000,50000,200000]}
    const fields=['seats','watches','items','comments','models','requests']
    modal(tr('Edit contract'),select('preset',tr('Apply quota preset'),{'':tr('Keep current limits'),basic:tr('Basic'),professional:tr('Professional'),enterprise:tr('Enterprise')})+
      input('plan',tr('Plan name'),u.plan,'required maxlength=48')+input('order',tr('Order number'),u.order,'required')+input('until',tr('Ends at midnight UTC'),u.until?new Date(u.until*1000).toISOString().slice(0,10):until(),'type=date required')+
      Object.entries({items:tr('Monthly posts'),comments:tr('Monthly comments'),requests:tr('Monthly source requests'),models:tr('Monthly model calls'),seats:tr('Seats'),watches:tr('Monitor limit'),fee_cents:tr('Monthly fee (fen)')}).map(([k,v])=>input(k,v,u[k]||0,'type=number required')).join('')+
      `<p>${tr('Enter costs in fen per thousand requests or records. Leave blank if unpriced or enter 0 for free.')}</p>`+
      Object.entries({requests_rate:tr('Platform requests'),models_rate:tr('Model calls'),comments_rate:tr('Comments')}).map(([k,v])=>input(k,v+tr(' (fen per 1,000)'),u[k]??'','type=number min=0')).join('')+
      check('active',tr('Enable project. Disabling pauses jobs and revokes approvals.'),cache.usage.active),async d=>{
        delete d.preset
        for(const k of ['requests_rate','models_rate','comments_rate'])if(box.querySelector('[name='+k+']').value==='')d[k]=null
        await request('/contract',{...d,until:asStamp(d.until)},'PUT');box.close();await start(pid());return true
      })
    const f=box.querySelector('form').elements
    f.preset.onchange=()=>{
      const k=f.preset.value
      f.plan.value=k?f.preset.selectedOptions[0].text:u.plan
      fields.forEach((field,i)=>{f[field].value=k?plans[k][i]:u[field]})
    }
    return
  }
  if(op==='statement')return modal(tr('Finalize past usage'),input('month',tr('Billing period'),'','type=month required'),async d=>{modal(tr('Monthly statement'),json(await request('/statements/'+d.month,{})));return true})
  if(op==='report')return modal(tr('Request redacted report'),input('days',tr('Days to include'),7,'type=number min=1 max=90')+check('yesterday',tr('Previous day only'))+input('purpose',tr('Purpose and recipients'),'','required'),async d=>{await request('/reports',d)})
  if(op==='download'){
    const a=document.createElement('a')
    a.href=URL.createObjectURL(await request('/reports/'+id+'/download',{},'POST',{},true))
    a.download='waves-'+id+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
  }
  if(op==='job'){
    const j=await request('/jobs/'+id)
    return modal(tr('Job details'),json(j)+(['failed','unknown'].includes(j.state)&&['test','notify','digest'].includes(j.kind)&&role('lead','admin')?button('retry',tr('Retry delivery'),j.id):''))
  }
  if(op==='run')await request('/monitors/'+id+'/runs',{},'POST',{'Idempotency-Key':key()})
  const ops={
    remove:['/members/'+id,tr('Remove this member and revoke their sessions'),'DELETE'],revoke:['/permits/'+id,tr('Revoke access, hide the content and delete the associated posts'),'DELETE'],
    erase:['/items/'+id,tr('Permanently remove this post and prevent collection in the future'),'DELETE'],approveGrant:['/permits/'+id+'/approve',tr('Confirm the source permissions and all intended uses')],
    approveDest:['/destinations/'+id+'/approve',tr('Confirm who owns this destination and where the data goes')],disableDest:['/destinations/'+id+'/disable',tr('Disable and delete destination credentials')],
    verifyDest:['/destinations/'+id+'/verify',tr('Confirm the test message arrived at the correct destination')],testDest:['/destinations/'+id+'/test',tr('Send a test message to the approved destination')],
    retry:['/jobs/'+id+'/retry',tr('Retry delivery even though it may duplicate the message')],approveReport:['/reports/'+id+'/approve',tr('Allow the requester to download this redacted report')],
    recheck:['/items/'+id+'/reanalyze?confirm=true',tr('Reanalyze using model quota without resending notifications')]}
  if(ops[op]){
    const [path,msg,m='POST']=ops[op]
    if(!await confirmAction(msg+tr('?')))return
    await request(path,m==='DELETE'?undefined:{},m)
    if(box.open)box.close()
  }
  await render()
  flash(op==='run'||op==='testDest'?tr('Queued. Check Delivery & jobs for updates.'):tr('Completed'))
}
root.addEventListener('click',async e=>{
  const b=e.target.closest('button[data-op]')
  if(!b||b.dataset.op==='preview')return
  b.disabled=true
  try{await action(b.dataset.op,b.dataset.id||'')}catch(e){fail(e)}finally{b.disabled=false}
})
root.addEventListener('change',e=>{
  const el=e.target
  if(el.name==='project'){tab='home';cache={};criteria={};filter=cursor='';offset=0;main.replaceChildren();seq++;start(el.value).catch(fail)}
  if(el.hasAttribute('data-filter')){
    if(el.name==='filter')filter=el.value
    else if(!el.value)delete criteria[el.name]
    else criteria[el.name]=el.value
    cursor=''
    render()
  }
})
start().catch(fail)
}
