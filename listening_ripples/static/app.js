import {confirmAction,enhanceControls} from './controls.js'
import {bindVerification,mailNotice,verificationField} from './registration.js'
import {pipelineCheck} from './checks.js'
import {discussion,rowFeedback} from './discussion.js'
import {preferences} from './preferences.js'
import {lang, locales, setLang, t} from './i18n.js'
import {icon, waves, charts} from './graphics.js'
import {paletteButton} from './themes.js'
import {feedHeading,rankingNote,rankHeading,rankCell,rankSummary,rankDetails} from './ranking.js'
import {heatPanel,bindHeatmap,hourLabel,metricName} from './heatmap.js'
import {bindRegionPanel,regionPanel,regionDetails} from './regions.js'

const doc = document.documentElement
doc.dataset.theme = localStorage.getItem('waves.theme') === 'dark' ? 'dark' : 'light'
const $ = id => document.getElementById(id)
const root = $('root'), modal = $('modal')
const platforms = ['douyin','zhihu','weibo','xiaohongshu']
const periods = [7,14,30,90]
const esc = s => String(s ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const brand = () => `<div class="brand">
  <span class="signal" aria-hidden="true">${[10,22,36,24,32,20,10].map((height,i)=>
    `<i style="height:${height}px;--bar:${i}"></i>`).join('')}</span>${t('brand')}</div>`
const repositoryLink = () => `<a class="repository" href="https://github.com/lucky-y8/listening-to-waves"
  target="_blank" rel="noopener noreferrer" title="lucky-y8/listening-to-waves">
  <img src="/github.svg" width="20" height="20" alt="">${t('repository')}${icon('external',14)}</a>`
const time = stamp => stamp ? new Date(stamp*1000).toLocaleString(lang, {
  month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',timeZone:'UTC'
}) : t('never')
const options = (entries,current) => Object.entries(entries).map(([v,label]) =>
  `<option value="${esc(v)}" ${String(current)===v?'selected':''}>${esc(label)}</option>`).join('')
const themeButton = () => doc.dataset.theme==='dark'
  ? btn('theme','light','sun','plain',true) : btn('theme','dark','moon','plain',true)
const languages = () => `<div class="languages">${icon('globe',16)}<select id="language" aria-label="Language">${options(locales,lang)}</select></div>`
const badge = s => `<img class="platform" src="/platforms/${s}.png" alt="">${t(s)}`
const btn = (action, name, symbol, cls='', small=false) =>
  `<button type="button" class="${cls}" data-action="${action}" title="${t(name)}" aria-label="${t(name)}">${symbol?icon(symbol):''}${small?'':t(name)}</button>`
const primary = () => btn('create','newTask','plus','primary')
const authToken = () => sessionStorage.getItem('waves.auth')
const endpoint = '/api/v1/monitors'
const path = () => endpoint+'/'+current.id
let user, list, current, data, timer, register = false, registration = false, invited = false, needsOtp = false
let teamTarget = {}
let geoMode, hotFirst=false
let view='overview', days=7, filters={}, page=0, sequence=0, loading=false, pending=false
const pageSize=12
const talk=discussion({api,esc,time,toast,dialog,modal,options,refresh,handle,download,
  async reopen(id){
    const i=data?.items.findIndex(item=>item.id===id)
    if(i>=0){
      await details(i)
      modal.querySelector('.discussion')?.scrollIntoView({block:'start'})
    }
  }
})
const configPage=preferences({api,btn,esc,options,badge,modal,dialog,toast,refresh})
modal.addEventListener('close',()=>{if(!modal.open) modal.replaceChildren()})

function toast(msg) {
  clearTimeout(timer)
  if (modal.open) {
    const feedback = modal.querySelector('[role=status]')
    feedback.classList.remove('testSuccess')
    feedback.textContent = msg
    return
  }
  $('toast').textContent = msg
  $('toast').hidden = false
  timer=setTimeout(()=>$('toast').hidden=true,5000)
}
function error(e) {
  if(e.message==='email_code_invalid'&&$('signupCode')){
    mailNotice(e.message,true)
    $('signupCode').select()
    return
  }
  toast(t(e instanceof SyntaxError?'invalid':e.message?.match(/^[a-z_]+$/i)?e.message:'failed'))
}
function logout() {
  sessionStorage.removeItem('waves.auth')
  sequence++
  user = list = data = current = null
  modal.close()
  reset()
  register=invited=needsOtp=false
  teamTarget={}
  auth()
}
async function api(url,method='GET',payload,blob=false) {
  const headers = {}
  const token=authToken()
  if(token) headers.Authorization='Bearer '+token
  if(payload) headers['Content-Type']='application/json'
  const r=await fetch(url,{method,headers,body:JSON.stringify(payload),cache:'no-store'})
  if(!r.ok) {
    if(r.status===401 && token) logout()
    const {detail} = await r.json().catch(()=>({}))
    if(detail==='mfa_required'&&$('auth')) {
      needsOtp=true
      const otp=$('auth')?.elements.code
      if(otp){otp.parentElement.hidden=false;otp.focus()}
      throw Error('otp')
    }
    if(['email_code_invalid','email_code_limit','email_unavailable','email_delivery_failed','registration_closed'].includes(detail)){
      const error=new Error(detail)
      error.retryAfter=Number(r.headers.get('Retry-After'))||0
      throw error
    }
    if(detail==='invalid_settings'&&(url.startsWith('/api/v1/users/')||url.endsWith('/invitations/signup')))throw Error('invalid')
    if(['login_cooldown','invitation_invalid','existing_account','source_not_approved','watch_limit','item_limit','project_paused','already_linked','mfa_required'].includes(detail))throw Error(detail)
    if(['busy','source_mismatch','invalid_settings','config_key_missing','config_key_invalid','model_offline','test_cooldown','cloud_unavailable','llm_key_required','embedding_failed','embedding_key_required','embedding_required'].includes(detail)) throw Error(detail)
    if(r.status===422) throw Error('invalid')
    if(url.endsWith('/login')) throw Error('invalidLogin')
    if(url.endsWith('/register')&&[400,409].includes(r.status)) throw Error('duplicate')
    throw Error('failed')
  }
  if(r.status===204) return
  return blob?r.blob():r.json()
}
function auth(draft) {
  delete root.dataset.chart
  document.documentElement.lang=lang
  document.title=t('brand')+' · '+t(register?'register':'login')
  root.innerHTML=`<main class="auth">
    <section class="hero">${brand()}<div><h1>${t('motto')}</h1><p>${t('intro')}</p></div>${waves()}<small>LISTENING TO WAVES</small></section>
    <section class="signin"><div class="authTools">${paletteButton()}${themeButton()}${languages()}</div>
      <form id="auth"><h2>${t(register?'register':'welcome')}</h2><p>${t(invited?'invitedSignupHint':register?'registerHint':'loginHint')}</p>
        <label>${t('email')}<input type="email" name="email" autocomplete="username" required placeholder="you@example.com"></label>
        ${invited?`<label>${t('invitation')}<input name="invite" required minlength="32" maxlength="128" autocomplete="off"></label>`:''}
        ${register?verificationField():''}
        <label>${t('password')}<input type="password" name="password" required minlength="6" autocomplete="${register?'new-password':'current-password'}" placeholder="${register?t('passwordHint'):'••••••••'}"></label>
        ${!register?`<label ${needsOtp?'':'hidden'}>${t('otp')}<input type="text" name="code" maxlength="6" inputmode="numeric" autocomplete="one-time-code"></label>`:''}
        <button class="primary">${t(register?'register':'login')}${icon('arrow')}</button>
        ${registration?`<footer>${t(register?'existing':'newUser')}${btn('switch',register?'login':'register',null,'link')}</footer>`:''}
        ${!register?btn('inviteSignup','join',null,'link'):!registration?btn('switch','login',null,'link'):''}
      </form>
      ${repositoryLink()}
    </section></main>`
  enhanceControls(root)
  if(draft)for(const [name,value] of draft)$('auth').elements.namedItem(name).value=value
  bindVerification($('auth'),api,handle)
  bindHeatmap(root)
}
function reset(next='overview') {
  if(next!=='team'&&location.hash.startsWith('#team/'))history.replaceState(null,'',location.pathname)
  page=0
  filters={}
  geoMode=undefined
  if(view!==next) hotFirst=false
  view=next
}
function query(includeOrder=true) {
  return new URLSearchParams({days,...filters,...(includeOrder&&hotFirst?{sort:hotFirst}:{}),...(view==='inbox'?{alerts:true}:{})})
}
async function refresh(id=current?.id, background=false) {
  const seq=++sequence
  loading=true
  try {
    const next=await api(endpoint)
    if(view==='preferences') await configPage.load()
    const selected=next.monitors.find(m=>m.id===id) || next.monitors[0]
    let stats
    if(selected) {
      stats=await api(`${endpoint}/${selected.id}/overview?${query()}&offset=${page*pageSize}&limit=${pageSize}`)
    }
    if(seq!==sequence) return
    if(background && list) {
      const newAlerts=next.monitors.filter(m=>next.unread[m.id]>(list.unread[m.id]||0))
      if(newAlerts.length) toast(t('notify')+' · '+newAlerts.map(m=>m.keyword).join(', '))
    }
    if(background && JSON.stringify([next,stats])===JSON.stringify([list,data])) return
    list=next
    current=selected
    data=stats
    render()
  } finally {
    if(seq===sequence) loading=false
  }
}
function render() {
  document.documentElement.lang=lang
  document.title=t('brand')+' · '+t(view)
  // Avoid replaying the chart entrance on polling, pagination or translation.
  const chart = view==='overview' && current ? current.id+'?'+query(false) : ''
  const reveal = chart && chart!==root.dataset.chart
  root.dataset.chart = chart
  const nav = ['overview','inbox','team','preferences'].map(key=>
    `<button data-action="${key}" class="${view===key?'selected':''}">${icon(key==='team'?'overview':key)}${t(key)}${key==='inbox'&&data?.unread?`<b>${data.unread}</b>`:''}</button>`).join('')
  const monitors=list.monitors.map(m=>
    `<button class="task ${m.id===current?.id?'chosen':''}" data-action="select" data-id="${m.id}"><i class="dot ${m.enabled&&list.scheduler?'on':''}"></i><span>${esc(m.keyword)}</span>${m.id!==current?.id&&list.unread[m.id]?`<b>${list.unread[m.id]}</b>`:''}</button>`).join('')
  root.innerHTML=`<div class="shell">
    <div class="shade" data-action="menu"></div>
    <nav>${brand()}<h5>${t('work')}</h5>${nav}
      <h5>${t('tasks')}${btn('create','newTask','plus','plain',true)}</h5>
      <div class="monitors">${monitors||`<p>${t('noTask')}</p>`}</div>
      ${repositoryLink()}
      <footer><b>${esc(user.email[0].toUpperCase())}</b><span>${esc(user.email)}</span>${btn('logout','logout','logout','plain',true)}</footer>
    </nav>
    <section class="workspace">
      <header><div>${btn('menu','menu','menu','plain menu',true)}<h2>${t(view)}</h2></div>
        <div class="headerActions">${!['preferences','team'].includes(view)?`<span class="refreshNote">${icon('radio',16)} ${t('autoRefresh')} · 30s</span>`:''}
          ${btn('refresh','refresh','refresh','plain',true)}${paletteButton()}${themeButton()}${languages()}${primary()}</div></header>
      <main class="content${reveal?' reveal':''}">${view==='team'?'<div id="teamPanel"></div>':view==='preferences'?configPage.page():current?dashboard():`<article class="empty first">${waves()}${icon('radio',44)}<h2>${t('start')}</h2><p>${t('startHint')}</p><div>${primary()}</div></article>`}</main>
    </section></div>`
  enhanceControls(root)
  if(view==='overview') bindRegionPanel(root)
  bindHeatmap(root,data,chart,(stamp,metric)=>handle(()=>hourPosts(stamp,metric)))
  if(view==='team'){
    const host=$('teamPanel')
    import('./enterprise.js').then(({mountTeam})=>{
      if(!host.isConnected) return
      mountTeam(host,teamTarget,(project,tab)=>{
        if(host.isConnected) teamTarget={project,tab}
      })
    }).catch(error)
  }
}
function matchedText(item) {
  const match = item.match
  if (!match) return esc(item.text.slice(0,250))
  return esc(match.before)+'<mark class="keywordHit">'+esc(match.hit)+'</mark>'+esc(match.after)
}
function analysisLabel(field,item) {
  const sentiment=field==='sentiment'
  const id=(item?'detail-':'feed-')+field
  const title=t(field+'Help')
  const label=!item?t(field):sentiment
    ? `<span class="pill ${item.sentiment}">${t(item.sentiment)}</span>`
    : `<b class="risk${item.risk}">${t('risk'+item.risk)}</b>`
  const levels=sentiment?['negative','positive','neutral']:[0,1,2,3]
  return `<span class="analysisLabel">${label}
    <button type="button" class="analysisInfo" aria-label="${title}" aria-describedby="${id}">${icon('info',16)}</button>
    <span id="${id}" class="analysisTip" role="tooltip" tabindex="-1" popover="manual" hidden>
      <strong>${title}</strong>
      ${item?`<span class="analysisMethod">${t('itemMethod')} · ${esc(t(item.method))}</span>`:''}
      <span>${t(field+'Rules')}</span>
      <span class="analysisScale">${levels.map(k=>`
        <b class="${sentiment?k:'risk'+k}">${t(sentiment?k:'risk'+k)}</b>
        <span>${t(sentiment?k+'Rule':'riskExample'+k)}</span>`).join('')}</span>
      <span>${t(sentiment?'sentimentExample':'negationRule')}</span>
      <span>${t(field+'Model')}</span>
      ${sentiment?'':`<span class="analysisCutoff">${t('alertCutoff',t('risk'+current.threshold))}</span>`}
    </span>
  </span>`
}
function dashboard() {
  const m=current
  geoMode ||= !data.geography?.region.covered && data.geography?.place.covered ? 'place' : 'region'
  const previous = root.querySelector('.period [aria-pressed=true]')?.dataset.id
  const jump = previous ? periods.indexOf(Number(previous))-periods.indexOf(days) : 0
  const state=!m.enabled?'manual':list.scheduler?'active':'paused'
  const running=m.lease_until*1000>Date.now()
  const result=Object.entries(m.results).map(([s,r])=>
    `<span class="${r.status==='ok'?'':'warn'}">${t(s)} · ${r.status==='ok'?t('added')+' '+r.added+' / '+r.received+(r.comments_added?' · '+t('sampleSize',r.comments_added):'')+(r.partial?' · '+t('partialFeed'):'')+(r.filtered?' · '+t('filtered',r.filtered):''):t(r.status)}</span>`).join('')
  return `<section class="taskHead">
    <div><h1>${esc(m.keyword)}${btn('edit','edit','edit','plain',true)}</h1>
      <p><i class="dot ${m.enabled&&list.scheduler?'on':''}"></i>${t(state)} · ${running?t('running'):time(m.last_run)+(m.last_run?' UTC':'')}</p></div>
    ${waves()}
    <div class="tools">
      <div class="period" role="group" aria-label="${t('period')}" style="--jump:${jump}">
        ${periods.map(n=>`<button type="button" data-action="period" data-id="${n}" title="${t('days',n)}" aria-pressed="${days===n}">${t('recent',n)}</button>`).join('')}
      </div>
      ${btn('print','print','print','',true)}${btn('report','report','report')}
      ${view==='inbox'?btn('collectSources',running?'running':'run','refresh')+btn('schedulePush','pushTitle','timer')+btn('sendNow','sendNow','run','primary'):btn('import','import','import')+btn('run',running?'running':'run','run','primary')}
    </div></section>
    <div class="results">${view==='inbox'?btn('reportPlan','aiDaily','model','link'):''}${btn('checks','pipelineCheck','radio','link')}${btn('connectors','connectors',null,'link')}${btn('linkTask',data.team?'manageLink':'teamLink',null,'link')}${data.team?`<span>${esc(data.team.name)} · ${esc(t(data.team.state))}</span>${btn('teamQueue','teamQueue',null,'link')}`:''}</div>
    ${result||data.excluded?`<div class="results">${result}${data.excluded?`<span>${t('hiddenOffTopic',data.excluded)}</span>`:''}${Object.values(m.results).some(r=>r.semantic==='unavailable')?`<span class="warn">${t('semanticUnavailable')}</span>`:''}</div>`:''}
    ${view==='overview'?charts(data,platforms)+regionPanel(data,geoMode,filters[geoMode]):''}
    ${view==='overview'&&data.hours?heatPanel():''}
    <article class="feed"><div class="panelHead">${feedHeading(view==='inbox',hotFirst,data.total)}
      <div class="filters">
        ${filters.event?btn('clear','allEvents',null,'link'):view==='overview'&&(list.semantic||filters.grouped||data.items.some(i=>i.event))?selector('grouped','allPostsView',{true:t('byEvent')}):''}
        ${view==='inbox'?selector('unread','allAlerts',{true:t('unread')}):''}
        ${selector('risk','allRisks',Object.fromEntries((view==='inbox'?[1,2,3]:[0,1,2,3]).map(n=>[n,t('risk'+n)])))}
        ${selector('source','allSources',Object.fromEntries(platforms.map(k=>[k,t(k)])))}
        ${selector('sentiment','allSentiments',Object.fromEntries(['positive','neutral','negative'].map(k=>[k,t(k)])))}
        ${selector('language','allLang',Object.fromEntries(data.languages.map(k=>[k,locales[k]||k])))}
        ${Object.keys(filters).length?btn('clear','reset','close','plain',true):''}
      </div></div>
      ${hotFirst==='heat'&&data.total?rankingNote(data):hotFirst?'<div class="rankNote">'+t(hotFirst==='risk'?'riskOrderHint':hotFirst+'Hint')+'</div>':''}
      ${data.items.length?`<div class="columnNames">
        <span>${t('platform')}</span><span>${t('content')}</span>${rankHeading()}${analysisLabel('sentiment')}
        ${analysisLabel('level')}<span>${t('collected')} · UTC</span></div>`:''}
      ${data.items.map((item,i)=>`<button class="row" data-action="detail" data-id="${i}">
        <span class="source">${badge(item.source)}</span>
        <span class="postSummary"><span class="snippet" dir="auto">${data.team?.states?.[item.alert_id]?`<b class="eventCount">${esc(t(data.team.states[item.alert_id]))}</b>`:''}${item.related>1?`<b class="eventCount">${t('related',item.related)}</b>`:''}${matchedText(item)}</span>${hotFirst==='heat'?rankSummary(item):''}${rowFeedback(item,hotFirst)}</span>
        ${rankCell(item)}
        <span class="pill ${item.sentiment}">${t(item.sentiment)}</span>
        <span class="risk risk${item.risk}">${item.alert_id&&!item.read_at?'<i class="dot"></i>':''}${t('risk'+item.risk)}</span>
        <time>${time(item.collected_at)}</time>${icon('nextPage',15)}</button>`).join('')||
        `<div class="empty">${icon('inbox',30)}<h3>${t('none')}</h3>${view==='inbox'||Object.keys(filters).length?'':'<p>'+t('connect')+'</p>'}</div>`}
      <footer><small>${t('utc')}<span class="print"> · ${t('pageNote')}</span></small>
       <div><button data-action="prev" aria-label="${t('prev')}" ${page?'':'disabled'}>${icon('prev')}</button>
       ${page+1} / ${Math.max(1,Math.ceil(data.total/pageSize))}
       <button data-action="next" aria-label="${t('nextPage')}" ${(page+1)*pageSize>=data.total?'disabled':''}>${icon('nextPage')}</button></div></footer>
    </article>`
}
function selector(name,title,entries) {
  return `<select aria-label="${t(title)}" data-filter="${name}">${options({'':t(title)},filters[name]||'')}${options(entries,filters[name])}</select>`
}
function dialog(name,html) {
  modal.innerHTML=`<div class="modalHead"><h2 id="modalTitle">${t(name)}</h2>${btn('close','close','close','plain',true)}</div>
    <div class="modalBody">${html}<div role="status"></div></div>`
  enhanceControls(modal)
  modal.showModal()
}
function collectSources() {
  if(current.lease_until*1000>Date.now()) return toast(t('busy'))
  const selected=current.sources.includes(filters.source)?filters.source:null
  dialog('collectSources',`<form id="collectSources" data-monitor="${current.id}">
    <div class="collectionHead"><strong>${esc(current.keyword)}</strong>${btn('toggleSources','selectAll',null,'link')}</div>
    <div class="checks" role="group" aria-label="${t('sources')}">${current.sources.map(s=>
      `<label><input type="checkbox" name="sources" value="${s}" ${!selected||s===selected?'checked':''}>
        <span class="source">${badge(s)}</span></label>`).join('')}</div>
    <p>${t('collectHint')}</p>
    <footer><small aria-live="polite"></small><button class="primary">${t('run')}</button></footer>
  </form>`)
  updateSelection()
}
function updateSelection(toggle=false) {
  const form=$('collectSources')
  const inputs=[...form.querySelectorAll('input[name=sources]')]
  if(toggle) {
    const select=inputs.some(input=>!input.checked)
    inputs.forEach(input=>input.checked=select)
  }
  const count=inputs.filter(input=>input.checked).length
  const button=form.querySelector('[data-action=toggleSources]')
  const label=t(count===inputs.length?'clearSelection':'selectAll')
  button.title=button.textContent=label
  button.setAttribute('aria-label',label)
  form.querySelector('small').textContent=t('sourceCount',count+' / '+inputs.length)
  form.querySelector('.primary').disabled=!count
}
function edit(m) {
  dialog(m?'edit':'newTask',`<form id="task" data-mode="${m?'edit':'create'}">
    <label>${t('keyword')}<input name="keyword" required maxlength="100" placeholder="${t('keywordHint')}" ${m?'readonly':''} value="${esc(m?.keyword)}"></label>
    <label class="toggle">${t('exactMatch')}<span class="switch"><input name="exact_match" type="checkbox" role="switch" ${(m?.exact_match??true)?'checked':''}><span></span></span></label>
    <p>${t('exactHint')}</p>
    <label>${t('sources')}</label>
    <div class="checks">${platforms.map(k=>`<label><input type="checkbox" name="sources" value="${k}" ${(m?m.sources.includes(k):list.sources[k])?'checked':''}><span class="source">${badge(k)}</span>
      <small>${t(list.sources[k]?'configured':'unconfigured')}</small></label>`).join('')}</div>
    <label>${t('locale')}<select name="locale">${options(locales,m?.locale||lang)}</select></label>
    <label>${t('threshold')}<select name="threshold">${options({1:t('risk1'),2:t('risk2'),3:t('risk3')},m?.threshold||2)}</select></label>
    <label class="toggle">${t('auto')}<span class="switch"><input name="enabled" type="checkbox" role="switch" ${m?.enabled?'checked':''}><span></span></span></label>
    <label>${t('interval')}<input name="interval_minutes" type="number" min="15" max="1440" required value="${m?.interval_minutes||60}"></label>
    <p>${t('future')} ${list.scheduler?'':t(list.scheduler_available?'accountPaused':'paused')} ${m?.enabled&&list.scheduler?t('next')+' '+time(m.next_run)+' UTC':''}</p>
    <footer>${m?btn('delete','delete',null,'danger'):''}<button class="primary">${t('save')}</button></footer></form>`)
}
async function hourPosts(hour,metric,offset=0,source=null) {
  const params=query()
  const limit=8
  params.set('hour',hour)
  params.set('heat_metric',metric)
  params.set('offset',offset)
  params.set('limit',limit)
  const result=await api(path()+'/overview?'+params)
  if(source && (!source.isConnected || !modal.open)) return
  dialog('heatPosts',`<div class="heatPosts">
    <div class="heatTime">${hourLabel(hour)} UTC · ${metricName(metric)} ${result.total}</div>
    ${result.items.map(m=>`<div class="heatPost">
      <div class="source">${badge(m.source)}<small>${time(m.collected_at)} UTC</small>
        <span class="pill ${m.sentiment}">${t(m.sentiment)}</span>
        <b class="risk${m.risk}">${t('risk'+m.risk)}</b>
      </div>
      <div class="original" dir="auto">${esc(m.text)}</div>
      ${m.url?`<a target="_blank" rel="noopener noreferrer" href="${esc(m.url)}">${t('link')} ↗</a>`:''}
    </div>`).join('')||`<p>${t('heatEmpty')}</p>`}
    ${result.total>limit?`<footer>
      <button type="button" data-shift="-1" ${offset===0?'disabled':''}>${t('prev')}</button>
      ${1+offset/limit} / ${Math.ceil(result.total/limit)}
      <button type="button" data-shift="1" ${offset+limit>=result.total?'disabled':''}>${t('nextPage')}</button>
    </footer>`:''}
  </div>`)
  for(const b of modal.querySelectorAll('[data-shift]'))
    b.onclick=()=>handle(()=>hourPosts(hour,metric,offset+limit*Number(b.dataset.shift),b))
}
async function details(i) {
  const m=data.items[i]
  dialog('details',`<div class="source">${badge(m.source)} · ${t(m.origin)} · ${esc(m.language)} · ${time(m.published_at||m.collected_at)} UTC</div>
    <div class="tags">${analysisLabel('sentiment',m)}${analysisLabel('level',m)}${t(m.topic)}</div>
    ${rankDetails(m,time)}
    ${regionDetails(m)}
    ${m.match?`<h4>${t('matchedPassage')}</h4><p dir="auto">${matchedText(m)}</p>`:''}
    ${!m.match||!['rules','fallback'].includes(m.method)?`<h4>${t('summary')} · ${t(m.method)}</h4><p dir="auto">${esc(m.summary)}</p>`:''}
    <h4>${t('original')} ${esc(m.author)}</h4><div class="original" dir="auto">${esc(m.text)}</div>
    <div class="discussion" aria-live="polite"></div>
    ${m.duplicate?`<p>${t('nearDuplicate')}</p>`:''}
    ${m.related>1&&!filters.event?`<button type="button" data-action="related" data-id="${i}" class="link">${t('related',m.related)} ↗</button>`:''}
    ${m.alert_id&&data.team?`<button data-action="${data.team.cases[m.alert_id]?'teamCase':'shareCase'}" data-id="${m.alert_id}">${data.team.cases[m.alert_id]?t('teamQueue'):t('shareCase')}</button>`:''}
    <footer>${m.url?`<a target="_blank" rel="noopener noreferrer" href="${esc(m.url)}">${t('link')} ↗</a>`:''}
    ${m.alert_id?(m.read_at?t('read'):`<button class="primary" data-action="read" data-id="${m.alert_id}">${t('mark')}</button>`):''}</footer>`)
  await talk.read(modal.querySelector('.discussion'),path()+'/posts/'+m.id,m)
}
function teamHash(){
  const [,project,caseId]=location.hash.split('/')
  teamTarget={project,case:caseId,tab:caseId?'alerts':'home'}
  reset('team')
}
function openTeam(project,caseId,tab='home'){
  modal.close()
  teamTarget={project,case:caseId,tab}
  reset('team')
  return refresh()
}
async function linkTask(){
  const {projects}=await api('/api/v2/projects')
  const available=projects.filter(p=>p.active&&['lead','admin'].includes(p.role))
  dialog(data.team?'manageLink':'teamLink',data.team?`<p>${esc(data.team.name)} · ${esc(t(data.team.state))}</p>
    <p>${t('teamUnlinkNotice')}</p>
    ${btn('teamQueue','teamQueue',null,'primary')}${btn('unlinkTask','teamOff',null,'danger')}`:
    available.length?`<form id="linkTask">
    <label>${t('teamProject')}<select name="project_id">${options(Object.fromEntries(available.map(p=>[p.id,p.company+' / '+p.name])))}</select></label>
    <label>${t('teamGroup')}<input name="team" required maxlength="40" value="${t('onCallGroup')}"></label>
    <p>${t('teamLinkNotice')}</p>
    <label><input type="checkbox" required> ${t('teamConsent')}</label>
    <button class="primary">${t('teamLink')}</button></form>`:
    `<p>${t('teamFirst')}</p>${btn('team','team',null,'primary')}`)
}
function download(blob,filename) {
  const a=document.createElement('a')
  a.href=URL.createObjectURL(blob)
  a.download=filename
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}

async function action(key,id) {
  if(key.startsWith('push-')) return configPage.push.open(key.slice(5))
  switch(key) {
    case 'theme': {
      doc.dataset.theme=doc.dataset.theme==='dark'?'light':'dark'
      localStorage.setItem('waves.theme',doc.dataset.theme)
      document.querySelector('[data-action=theme]').outerHTML=themeButton()
      return
    }
    case 'geoMode': {
      if(geoMode===id) return
      const previous=filters[geoMode]
      delete filters[geoMode]
      geoMode=id
      if(!previous) return render()
      page=0
      break
    }
    case 'geoSelect':
      if(filters[geoMode]!==id) {
        filters[geoMode]=id
        page=0
        break
      }
      // Selecting the active region again clears only the geographic filter.
    case 'geoClear':
      delete filters[geoMode]
      page=0
      break
    case 'checks': {
      const info=await api(path()+'/checks')
      dialog('pipelineCheck',pipelineCheck(info,current,{btn,badge,time,esc}))
      return
    }
    case 'connectors': return talk.center(path())
    case 'hotFirst': case 'recentFirst': case 'growth': case 'negative': case 'risk':
      hotFirst=key==='hotFirst'?'heat':key==='recentFirst'?false:key
      page=0
      break
    case 'period': days=id; page=0; break
    case 'logout': return logout()
    case 'inviteSignup': register=invited=true; return auth()
    case 'switch': invited=false;register=!register; return auth()
    case 'team': return openTeam(teamTarget.project,undefined,teamTarget.tab)
    case 'linkTask': return linkTask()
    case 'teamQueue': return openTeam(data.team?.project_id,undefined,'alerts')
    case 'teamCase': return openTeam(data.team.project_id,data.team.cases[String(id)],'alerts')
    case 'shareCase':
      await api(path()+'/team/alerts/'+id,'POST')
      modal.close()
      break
    case 'unlinkTask':
      if(!await confirmAction(t('teamConfirmOff')))return
      await api(path()+'/team','DELETE')
      modal.close()
      break
    case 'menu': return document.querySelector('.shell').classList.toggle('open')
    case 'close': return modal.close()
    case 'create': return edit()
    case 'edit': return edit(current)
    case 'detail': return details(id)
    case 'preferences': modal.close(); reset(key); break
    case 'douyin': case 'zhihu': case 'weibo': case 'xiaohongshu': return configPage.provider(key)
    case 'embedding': return configPage.embedding()
    case 'testDouyin': return configPage.testDouyin()
    case 'testEmbedding': return configPage.testEmbedding()
    case 'removeEmbedding': return configPage.removeEmbedding()
    case 'removeModel': return configPage.removeModel()
    case 'reportPlan': case 'schedulePush': case 'sendNow':
      await configPage.load()
      return configPage.push.choose(key,current.id,query(),current.keyword)
    case 'removeKey': return configPage.remove()
    case 'models': return configPage.models()
    case 'testPush': return configPage.push.test()
    case 'deletePush': return configPage.push.remove()
    case 'import':
      return dialog('import',`<p>${t('importHint')}</p>${btn('template','template','report','link')}
        <form id="upload"><input required type="file" accept=".json,application/json" name="file"><button class="primary">${t('import')}</button></form>`)
    case 'template':
      return download(new Blob([JSON.stringify([{source:current?.sources[0]||'zhihu',
        external_id:'example-1',region:t('sampleRegion'),likes:38,comments:8,shares:4,favorites:6,text:(current?.keyword||'')+' '+t('samplePost'),
        comment_items:[{external_id:'c1',author:t('sampleAuthor'),text:t('sampleComment'),likes:7},
          {external_id:'c2',parent_id:'c1',text:t('sampleReply'),likes:2}]}],null,2)],{type:'application/json'}),'template.json')
    case 'print': return window.print()
    case 'report': return download(await api(path()+'/report.csv?'+query()+'&locale='+lang,'GET',undefined,true),`waves-${current.id}.csv`)
    case 'select': reset(view==='inbox'?'inbox':'overview'); return refresh(id)
    case 'overview': case 'inbox': reset(key); break
    case 'clear': reset(view); break
    case 'related':
      delete filters.grouped
      filters.event=data.items[id].event
      modal.close()
      page=0
      break
    case 'prev': page--; break
    case 'next': page++; break
    case 'collectSources': return collectSources()
    case 'toggleSources': return updateSelection(true)
    case 'run': await api(path()+'/run','POST'); reset(); break
    case 'read':
      await api(path()+'/alerts/'+id+'/read','POST')
      modal.close()
      if(filters.unread&&data.items.length===1) page=Math.max(page-1,0)
      break
    case 'delete':
      if(!await confirmAction(t('confirmDelete'))) return
      await api(path(),'DELETE')
      modal.close()
      reset()
      return refresh(null)
  }
  return refresh()
}
async function submit(form) {
  const fields=new FormData(form)
  if(form.id==='auth') {
    const body=Object.fromEntries(fields)
    if(invited){
      await api('/api/v2/invitations/signup','POST',{email:body.email,password:body.password,code:body.invite.trim(),email_code:body.email_code})
      delete body.invite
    }else if(register) await api('/api/v1/users/register','POST',body)
    delete body.email_code
    if(!body.code)delete body.code
    const r=await api('/api/v1/users/login','POST',body)
    sessionStorage.setItem('waves.auth',r.access_token)
    user=r.user
    if(invited||location.hash.startsWith('#team/'))teamHash()
    invited=needsOtp=false
    return refresh()
  }
  if(form.id==='collectSources') {
    const sources=fields.getAll('sources')
    if(!sources.length) return toast(t('oneSource'))
    const button=form.querySelector('.primary')
    form.querySelectorAll('input,button').forEach(el=>el.disabled=true)
    button.textContent=t('running')
    try {
      await api(`${endpoint}/${form.dataset.monitor}/run`,'POST',{sources})
    } finally {
      form.querySelectorAll('input,button').forEach(el=>el.disabled=false)
      button.textContent=t('run')
    }
    modal.close()
    page=0
    return refresh(Number(form.dataset.monitor))
  }
  if(form.id==='linkTask') {
    await api(path()+'/team','PUT',Object.fromEntries(fields))
    modal.close()
    return refresh()
  }
  if(['preferences','credentials','embeddingSettings'].includes(form.id)) return configPage.submit(form,fields)
  if(form.id==='choosePush') return configPage.push.chooseSubmit(form,fields)
  if(form.id==='push') return configPage.push.submit(form,fields)
  let m
  if(form.id==='task') {
    const sources=fields.getAll('sources')
    if(!sources.length) return toast(t('oneSource'))
    const creating=form.dataset.mode==='create'
    m=await api(creating?endpoint:path(),creating?'POST':'PUT',{
      ...Object.fromEntries(fields),sources,exact_match:fields.has('exact_match'),enabled:fields.has('enabled')
    })
  } else {
    const file=fields.get('file')
    if(file.size>3000000) throw Error('invalid')
    const posts=JSON.parse(await file.text())
    m=await api(path()+'/import','POST',posts)
  }
  modal.close()
  reset()
  await refresh(m.id)
}
async function handle(fn) {
  if(pending) return
  pending=true
  const wait=setTimeout(()=>document.body.classList.add('waiting'),350)
  try { await fn() } catch(e) { error(e) } finally {
    clearTimeout(wait)
    document.body.classList.remove('waiting')
    pending=false
  }
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-action]')
  if(b) handle(()=>action(b.dataset.action,b.dataset.region??Number(b.dataset.id)))
})
document.addEventListener('submit',e=>{
  e.preventDefault()
  handle(()=>submit(e.target))
})
document.addEventListener('change',e=>{
  if(e.target.form?.id==='collectSources') return updateSelection()
  configPage.changed(e.target)
  const {id,value,dataset}=e.target
  if(id==='language') {
    const form=$('auth') || $('preferences')
    const draft=form && new FormData(form)
    const modelName=$('modelName')?.value
    setLang(value)
    if(user&&list) render()
    else auth(form?.id==='auth'?draft:null)
    if(form?.id==='preferences' && $('preferences')){
      $('engine').value=draft.get('engine')
      $('engine').dispatchEvent(new Event('change',{bubbles:true}))
      $('modelName').value=modelName
      $('preferences').elements.scheduled.checked=draft.has('scheduled')
    }
    return
  }
  if(dataset.filter) {
    if(value) filters[dataset.filter]=value
    else delete filters[dataset.filter]
  } else return
  page=0
  handle(()=>refresh())
})
setInterval(()=>{
  if(user&&list&&!['preferences','team'].includes(view)&&!document.querySelector('.choices,.analysisTip:not([hidden]),#palettePanel:popover-open')&&!pending&&!loading&&!modal.open&&!document.hidden)
    refresh(current?.id,true).catch(error)
},30000)

async function start() {
  const health=await api('/health')
  registration=health.registration
  if(!authToken()) return auth()
  if(location.hash.startsWith('#team/'))teamHash()
  user=await api('/api/v1/users/me')
  await refresh()
}
window.addEventListener('hashchange',()=>{
  if(user&&location.hash.startsWith('#team/')){
    modal.close()
    teamHash()
    refresh().catch(error)
  }
})
start().catch(e=>{auth();error(e)})
