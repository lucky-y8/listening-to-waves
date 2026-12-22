import {enhanceControls} from './controls.js'
import {preferences} from './preferences.js'
import {lang, locales, setLang, t} from './i18n.js'
import {icon, waves, charts} from './graphics.js'
import {paletteButton} from './themes.js'

const doc = document.documentElement
doc.dataset.theme = localStorage.getItem('waves.theme') === 'dark' ? 'dark' : 'light'
const $ = id => document.getElementById(id)
const root = $('root'), modal = $('modal')
const platforms = ['douyin','zhihu','weibo']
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
const badge = s => `<i class="platform ${s}">${{douyin:'♪',zhihu:'知',weibo:'微'}[s]}</i>${t(s)}`
const btn = (action, name, symbol, cls='', small=false) =>
  `<button type="button" class="${cls}" data-action="${action}" title="${t(name)}" aria-label="${t(name)}">${symbol?icon(symbol):''}${small?'':t(name)}</button>`
const primary = () => btn('create','newTask','plus','primary')
const authToken = () => sessionStorage.getItem('waves.auth')
const endpoint = '/api/v1/monitors'
const path = () => endpoint+'/'+current.id
let user, list, current, data, timer, register = false, registration = false
let view='overview', days=7, filters={}, page=0, sequence=0, loading=false, pending=false
const pageSize=12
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
  toast(t(e instanceof SyntaxError?'invalid':e.message?.match(/^[a-z_]+$/i)?e.message:'failed'))
}
function logout() {
  sessionStorage.removeItem('waves.auth')
  sequence++
  user = list = data = current = null
  modal.close()
  reset()
  register=false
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
    if(['busy','source_mismatch','invalid_settings','config_key_missing','config_key_invalid','model_offline','test_cooldown'].includes(detail)) throw Error(detail)
    if(r.status===422) throw Error('invalid')
    if(url.endsWith('/login')) throw Error('invalidLogin')
    if(url.endsWith('/register')&&[400,409].includes(r.status)) throw Error('duplicate')
    throw Error('failed')
  }
  if(r.status===204) return
  return blob?r.blob():r.json()
}
function auth() {
  delete root.dataset.chart
  document.documentElement.lang=lang
  document.title=t('brand')+' · '+t(register?'register':'login')
  root.innerHTML=`<main class="auth">
    <section class="hero">${brand()}<div><h1>${t('motto')}</h1><p>${t('intro')}</p></div>${waves()}<small>LISTENING TO WAVES</small></section>
    <section class="signin"><div class="authTools">${paletteButton()}${themeButton()}${languages()}</div>
      <form id="auth"><h2>${t(register?'register':'welcome')}</h2><p>${t(register?'registerHint':'loginHint')}</p>
        <label>${t('email')}<input type="email" name="email" autocomplete="username" required placeholder="you@example.com"></label>
        <label>${t('password')}<input type="password" name="password" required minlength="6" autocomplete="${register?'new-password':'current-password'}" placeholder="${register?t('passwordHint'):'••••••••'}"></label>
        <button class="primary">${t(register?'register':'login')}${icon('arrow')}</button>
        ${registration?`<footer>${t(register?'existing':'newUser')}${btn('switch',register?'login':'register',null,'link')}</footer>`:''}
      </form>
      ${repositoryLink()}
    </section></main>`
  enhanceControls(root)
}
function reset(next='overview') {
  page=0
  filters={}
  view=next
}
function query() {
  return new URLSearchParams({days,...filters,...(view==='inbox'?{alerts:true}:{})})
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
  const chart = view==='overview' && current ? current.id+'?'+query() : ''
  const reveal = chart && chart!==root.dataset.chart
  root.dataset.chart = chart
  const nav = ['overview','inbox','preferences'].map(key=>
    `<button data-action="${key}" class="${view===key?'selected':''}">${icon(key)}${t(key)}${key==='inbox'&&data?.unread?`<b>${data.unread}</b>`:''}</button>`).join('')
  const monitors=list.monitors.map(m=>
    `<button class="task ${m.id===current?.id?'chosen':''}" data-action="select" data-id="${m.id}"><i class="dot ${m.enabled&&list.scheduler?'on':''}"></i><span>${esc(m.keyword)}</span>${m.demo?`<small>${t('demo')}</small>`:''}${m.id!==current?.id&&list.unread[m.id]?`<b>${list.unread[m.id]}</b>`:''}</button>`).join('')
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
        <div class="headerActions">${view!=='preferences'?`<span class="refreshNote">${icon('radio',16)} ${t('autoRefresh')} · 30s</span>`:''}
          ${btn('refresh','refresh','refresh','plain',true)}${paletteButton()}${themeButton()}${languages()}${primary()}</div></header>
      <main class="content${reveal?' reveal':''}">${view==='preferences'?configPage.page():current?dashboard():`<article class="empty first">${waves()}${icon('radio',44)}<h2>${t('start')}</h2><p>${t('startHint')}</p><div>${primary()}${btn('demo','example','overview')}</div></article>`}</main>
    </section></div>`
  enhanceControls(root)
}
function dashboard() {
  const m=current, demo=m.demo
  const previous = root.querySelector('.period [aria-pressed=true]')?.dataset.id
  const jump = previous ? periods.indexOf(Number(previous))-periods.indexOf(days) : 0
  const state=demo?'demoHint':!m.enabled?'manual':list.scheduler?'active':'paused'
  const running=m.lease_until*1000>Date.now()
  const result=Object.entries(m.results).map(([s,r])=>
    `<span class="${r.status==='ok'?'':'warn'}">${t(s)} · ${r.status==='ok'?t('added')+' '+r.added+' / '+r.received:t(r.status)}</span>`).join('')
  return `<section class="taskHead">
    <div><h1>${esc(m.keyword)}${btn('edit','edit','edit','plain',true)}</h1>
      <p><i class="dot ${m.enabled&&list.scheduler?'on':''}"></i>${t(state)} ${demo?'':' · '+(running?t('running'):time(m.last_run)+(m.last_run?' UTC':''))}</p></div>
    ${waves()}
    <div class="tools">
      <div class="period" role="group" aria-label="${t('period')}" style="--jump:${jump}">
        ${periods.map(n=>`<button type="button" data-action="period" data-id="${n}" title="${t('days',n)}" aria-pressed="${days===n}">${t('recent',n)}</button>`).join('')}
      </div>
      ${btn('print','print','print','',true)}${btn('report','report','report')}
      ${demo?'':btn('import','import','import')+btn('run',running?'running':'run','run','primary')}
    </div></section>
    ${result?`<div class="results">${result}</div>`:''}
    ${view==='overview'?charts(data,platforms):''}
    <article class="feed"><div class="panelHead"><h3>${icon(view==='inbox'?'inbox':'radio')}${t(view==='inbox'?'inbox':'feed')} <small>${data.total}</small></h3>
      <div class="filters">
        ${view==='inbox'?selector('unread','allAlerts',{true:t('unread')}):''}
        ${selector('source','allSources',Object.fromEntries(platforms.map(k=>[k,t(k)])))}
        ${selector('sentiment','allSentiments',Object.fromEntries(['positive','neutral','negative'].map(k=>[k,t(k)])))}
        ${selector('language','allLang',Object.fromEntries(data.languages.map(k=>[k,locales[k]||k])))}
        ${Object.keys(filters).length?btn('clear','reset','close','plain',true):''}
      </div></div>
      ${data.items.length?`<div class="columnNames">
        <span>${t('platform')}</span><span>${t('content')}</span><span>${t('sentiment')}</span>
        <span>${t('level')}</span><span>${t('collected')} · UTC</span></div>`:''}
      ${data.items.map((item,i)=>`<button class="row" data-action="detail" data-id="${i}">
        <span class="source">${badge(item.source)}</span>
        <span class="snippet" dir="auto">${esc(item.text.slice(0,250))}</span>
        <span class="pill ${item.sentiment}">${t(item.sentiment)}</span>
        <span class="risk risk${item.risk}">${item.alert_id&&!item.read_at?'<i class="dot"></i>':''}${t('risk'+item.risk)}</span>
        <time>${time(item.collected_at)}</time>${icon('nextPage',15)}</button>`).join('')||
        `<div class="empty">${icon('inbox',30)}<h3>${t('none')}</h3>${demo||view==='inbox'||Object.keys(filters).length?'':'<p>'+t('connect')+'</p>'}</div>`}
      <footer><small>${t('utc')}<span class="print"> · ${t('pageNote')}</span></small>
       <div><button data-action="prev" aria-label="${t('prev')}" ${page?'':'disabled'}>${icon('prev')}</button>
       ${page+1} / ${Math.max(1,Math.ceil(data.total/pageSize))}
       <button data-action="next" aria-label="${t('nextPage')}" ${(page+1)*pageSize>=data.total?'disabled':''}>${icon('nextPage')}</button></div></footer>
    </article>`
}
function selector(name,title,entries) {
  return `<select aria-label="${t(title)}" data-filter="${name}">${options({'':t(title),...entries},filters[name]||'')}</select>`
}
function dialog(name,html) {
  modal.innerHTML=`<div class="panelHead"><h2>${t(name)}</h2>${btn('close','close','close','plain',true)}</div>${html}<div role="status"></div>`
  enhanceControls(modal)
  modal.showModal()
}
function edit(m) {
  if(m?.demo) return dialog('edit',`<p>${t('demoHint')}</p>${btn('delete','delete',null,'danger')}`)
  dialog(m?'edit':'newTask',`<form id="task" data-mode="${m?'edit':'create'}">
    <label>${t('keyword')}<input name="keyword" required maxlength="100" placeholder="${t('keywordHint')}" ${m?'readonly':''} value="${esc(m?.keyword)}"></label>
    <label>${t('sources')}</label>
    <div class="checks">${platforms.map(k=>`<label><input type="checkbox" name="sources" value="${k}" ${(m?.sources||platforms).includes(k)?'checked':''}><span class="source">${badge(k)}</span>
      <small>${t(list.sources[k]?'configured':'unconfigured')}</small></label>`).join('')}</div>
    <label>${t('locale')}<select name="locale">${options(locales,m?.locale||lang)}</select></label>
    <label>${t('threshold')}<select name="threshold">${options({1:t('risk1'),2:t('risk2'),3:t('risk3')},m?.threshold||2)}</select></label>
    <label class="toggle">${t('auto')}<span class="switch"><input name="enabled" type="checkbox" role="switch" ${m?.enabled?'checked':''}><span></span></span></label>
    <label>${t('interval')}<input name="interval_minutes" type="number" min="15" max="1440" required value="${m?.interval_minutes||60}"></label>
    <p>${t('future')} ${list.scheduler?'':t('paused')} ${m?.enabled&&list.scheduler?t('next')+' '+time(m.next_run)+' UTC':''}</p>
    <footer>${m?btn('delete','delete',null,'danger'):''}<button class="primary">${t('save')}</button></footer></form>`)
}
function details(i) {
  const m=data.items[i]
  dialog('details',`<div class="source">${badge(m.source)} · ${t(m.origin)} · ${esc(m.language)} · ${time(m.published_at||m.collected_at)} UTC</div>
    <div class="tags"><span class="pill ${m.sentiment}">${t(m.sentiment)}</span><b class="risk${m.risk}">${t('risk'+m.risk)}</b>${t(m.topic)}</div>
    <h4>${t('summary')} · ${t(m.method)}</h4><p dir="auto">${esc(m.summary)}</p>
    <h4>${t('original')} ${esc(m.author)}</h4><div class="original" dir="auto">${esc(m.text)}</div>
    <footer>${m.url?`<a target="_blank" rel="noopener noreferrer" href="${esc(m.url)}">${t('link')} ↗</a>`:''}
    ${m.alert_id?(m.read_at?t('read'):`<button class="primary" data-action="read" data-id="${m.alert_id}">${t('mark')}</button>`):''}</footer>`)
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
    case 'period': days=id; page=0; break
    case 'logout': return logout()
    case 'switch': register=!register; return auth()
    case 'menu': return document.querySelector('.shell').classList.toggle('open')
    case 'close': return modal.close()
    case 'create': return edit()
    case 'edit': return edit(current)
    case 'detail': return details(id)
    case 'preferences': reset(key); break
    case 'douyin': case 'zhihu': case 'weibo': return configPage.provider(key)
    case 'removeKey': return configPage.remove()
    case 'models': return configPage.models()
    case 'testPush': return configPage.push.test()
    case 'deletePush': return configPage.push.remove()
    case 'demo': {
      const m=await api(endpoint+'/demo?locale='+lang,'POST')
      modal.close()
      reset()
      return refresh(m.id)
    }
    case 'import':
      return dialog('import',`<p>${t('importHint')}</p>${btn('template','template','report','link')}
        <form id="upload"><input required type="file" accept=".json,application/json" name="file"><button class="primary">${t('import')}</button></form>`)
    case 'template':
      return download(new Blob([JSON.stringify([{source:current?.sources[0]||'zhihu',
        external_id:'example-1',text:'Great product! 体验不错。'}],null,2)],{type:'application/json'}),'template.json')
    case 'print': return window.print()
    case 'report': return download(await api(path()+'/report.csv?'+query()+'&locale='+lang,'GET',undefined,true),`waves-${current.id}.csv`)
    case 'select': reset(); return refresh(id)
    case 'overview': case 'inbox': reset(key); break
    case 'clear': reset(view); break
    case 'prev': page--; break
    case 'next': page++; break
    case 'run': await api(path()+'/run','POST'); reset(); break
    case 'read':
      await api(path()+'/alerts/'+id+'/read','POST')
      modal.close()
      if(filters.unread&&data.items.length===1) page=Math.max(page-1,0)
      break
    case 'delete':
      if(!confirm(t('confirmDelete'))) return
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
    if(register) await api('/api/v1/users/register','POST',body)
    const r=await api('/api/v1/users/login','POST',body)
    sessionStorage.setItem('waves.auth',r.access_token)
    user=r.user
    return refresh()
  }
  if(['preferences','credentials'].includes(form.id)) return configPage.submit(form,fields)
  if(form.id==='push') return configPage.push.submit(form,fields)
  let m
  if(form.id==='task') {
    const sources=fields.getAll('sources')
    if(!sources.length) return toast(t('oneSource'))
    const creating=form.dataset.mode==='create'
    m=await api(creating?endpoint:path(),creating?'POST':'PUT',{
      ...Object.fromEntries(fields),sources,enabled:fields.has('enabled')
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
  if(b) handle(()=>action(b.dataset.action,Number(b.dataset.id)))
})
document.addEventListener('submit',e=>{
  e.preventDefault()
  handle(()=>submit(e.target))
})
document.addEventListener('change',e=>{
  configPage.changed(e.target)
  const {id,value,dataset}=e.target
  if(id==='language') {
    const form=$('auth') || $('preferences')
    const draft=form && new FormData(form)
    const modelName=$('modelName')?.value
    setLang(value)
    if(user&&list) render()
    else auth()
    if(form?.id==='auth' && $('auth')){
      for(const [field,v] of draft) $('auth').elements.namedItem(field).value=v
    }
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
  if(user&&list&&view!=='preferences'&&!document.querySelector('.choices,#palettePanel:popover-open')&&!pending&&!loading&&!modal.open&&!document.hidden)
    refresh(current?.id,true).catch(error)
},30000)

async function start() {
  registration=(await api('/health')).registration
  if(!authToken()) return auth()
  user=await api('/api/v1/users/me')
  await refresh()
}
start().catch(e=>{auth();error(e)})
