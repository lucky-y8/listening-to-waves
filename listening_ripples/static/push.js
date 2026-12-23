import {confirmAction} from './controls.js'
import {lang, locales, t} from './i18n.js'
import {icon} from './graphics.js'

const endpoint = '/api/v1/settings/push'
const signingKey = ['secret', 'signingKey', '', true]
const channels = {
  feishu: [['webhook', 'Webhook', 'https://open.feishu.cn/open-apis/bot/v2/hook/…'], signingKey],
  dingtalk: [['webhook', 'Webhook', 'https://oapi.dingtalk.com/robot/send?access_token=…'], signingKey],
  wecom: [['webhook', 'Webhook', 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=…']],
  telegram: [['token', 'Bot Token', '123456:ABC…'], ['chat_id', 'Chat ID', '-100… / @channel']],
  email: [['recipient', 'recipient', 'you@example.com']],
  ntfy: [['topic', 'ntfyTopic'], ['token', 'Access Token', '', true]],
  bark: [['device_key', 'Device Key']],
  slack: [['webhook', 'Incoming Webhook', 'https://hooks.slack.com/services/…']]
}
const label = k => k==='email'?'mailChannel':k
const time = ts => new Date(ts*1000).toLocaleString(lang, {
  month:'short', day:'numeric', hour:'2-digit', minute:'2-digit', hourCycle:'h23', timeZone:'Asia/Shanghai'
})
const toggle = (name, title, on) => `<label class="toggle">${t(title)}
  <span class="switch"><input type="checkbox" role="switch" name="${name}" ${on?'checked':''}><span></span></span></label>`

const everyDay=[1,2,3,4,5,6,7], workdays=everyDay.slice(0,5)
const preset=days=>days?.join()===workdays.join()?'workdays':days?.length===7||!days?'allDays':'customDays'
const choices=(name,list,values,title)=>`<div class="pushChoices">${list.map(i=>
  `<label><input type="checkbox" name="${name}" value="${i}" ${values.includes(i)?'checked':''}>${t(title+i)}</label>`).join('')}</div>`

export function pushSettings({api,btn,esc,options,dialog,modal,toast,refresh}) {
  let saved, canSaveKeys, cloud, scheduler, selection, engine
  async function load() {
    saved = await api(endpoint)
  }
  function configure(p) {
    scheduler=p.scheduler_available
    canSaveKeys=p.can_save_keys
    engine=p.model==='@custom'?p.llm?.model:p.model==='@deepseek'?p.deepseek_model:
      p.model===null?(p.default_model||p.deepseek_model):p.model
    cloud=!!engine
  }
  function choose(action,mid,query,keyword) {
    const manual=action==='sendNow', report=action==='reportPlan'
    selection={mid,query,report}
    const enabled=Object.keys(channels).filter(k=>saved.channels[k]?.enabled)
    const list=manual?enabled:[...enabled,...Object.keys(channels).filter(k=>!enabled.includes(k))]
    if(!list.length) return dialog('sendNow',`<p>${t('noChannel')}</p>${btn('schedulePush','pushTitle','timer','primary')}`)
    dialog(manual?'sendNow':report?'aiDaily':'pushTitle',`<form id="choosePush" data-manual="${manual}">
      <p>${manual?esc(keyword)+' · '+t('sendHint'):t('pushHint')}</p>
      <label>${t('channelLabel')}<select name="channel">${options(Object.fromEntries(list.map(k=>
        [k,t(label(k))+' · '+(enabled.includes(k)?t('channelEnabled'):t(saved.channels[k]?'pushOff':'unconfigured'))])),list[0])}</select></label>
      ${manual?'':`<p>${t(report?'dailyHelp':'scheduleHelp')}</p>`}
      ${!manual&&!scheduler?`<p class="configNotice">${t('paused')}</p>`:''}
      <footer><button class="primary">${t(manual?'sendNow':'configure')}</button></footer>
    </form>`)
  }
  async function chooseSubmit(form,fields) {
    const k=fields.get('channel')
    if(form.dataset.manual!=='true') return open(k,selection.report)
    const result=await api(endpoint+'/'+k+'/send/'+selection.mid+'?'+selection.query,'POST')
    const feedback=modal.querySelector('[role=status]')
    feedback.textContent=result.status==='sent'?t('sendCount',result.count):t(result.status)
    feedback.classList.toggle('testSuccess',result.status==='sent')
  }
  function page() {
    const rows = Object.keys(channels).map(k=>{
      const item=saved.channels[k]
      const active=item?.enabled && scheduler
      const state=!item?'unconfigured':!active?'pushOff':item.instant?'instant':item.daily_at?
        t(preset(item.weekdays))+' '+item.daily_at:t('everyMinutes',item.interval_minutes)
      const failed=item?.status && !['sent','no_updates'].includes(item.status)
      return `<div class="provider">
        <div><div class="source">${t(label(k))}${item?.ai_daily?' · '+t('aiDaily'):''}${item?.report_at?' · '+t('aiDaily')+' '+item.report_at:''}</div>
          ${item?.last_run?`<small class="${failed?'pushError':''}">${time(item.last_run)} · ${t(item.status)}</small>`:''}
        </div>
        <span class="connection ${active?'ready':''}"><i class="dot"></i>${t(state)}</span>
        ${btn('push-'+k,item?'manage':'configure',null,'configButton')}
      </div>`
    }).join('')
    return `<article class="pushPanel">
      <h3>${icon('inbox')}${t('pushTitle')}</h3>
      <p>${t('pushHint')}</p>
      ${scheduler?'':`<div class="configNotice">${t('paused')}</div>`}
      <div class="pushGrid">${rows}</div>
    </article>`
  }
  function open(k,report=false) {
    const item=saved.channels[k]
    const daily=!!item?.daily_at||(!item&&report), instant=!!item?.instant
    const ai=report||!!(item?.ai_daily||item?.report_at)
    const repeat=preset(item?.weekdays)
    const fields=channels[k].map(([name,title,hint='',optional])=>
      `<label>${t(title)}${optional?' · '+t('optionalField'):''}
        <input name="${name}" type="${name==='recipient'?'email':'password'}" ${optional?'':'required'}
          maxlength="4096" autocomplete="new-password" spellcheck="false" placeholder="${hint}">
      </label>`).join('')
    const help = k==='ntfy'?t('ntfyHint'):k==='email'&&!saved.smtp_ready?t('smtp_missing'):''
    dialog(label(k),`<form id="push" data-provider="${k}" autocomplete="off">
      ${canSaveKeys?'':`<p class="configNotice">${t('config_key_missing')}</p>`}
      ${help?`<p class="configNotice">${help}</p>`:''}
      ${item?`<div class="savedNote">${icon('lock',16)}${t('personal')}${btn('testPush','testPush',null,'link')}</div>
        ${toggle('replace','replaceKey',false)}`:''}
      <fieldset ${item?'hidden disabled':''}>${fields}</fieldset>
      ${toggle('enabled','pushEnable',item?.enabled)}
      <div class="pushFields">
        <label>${t('pushFrequency')}<select name="mode">
          ${options({instant:t('instant'),interval:t('pushInterval'),daily:t('dailySlot')},daily?'daily':instant||!item?'instant':'interval')}</select></label>
        <label ${daily||instant||!item?'hidden':''}>${t('pushMinutes')}<input required name="interval_minutes" type="number"
          min="15" max="1440" value="${item?.interval_minutes||60}" ${daily||instant||!item?'disabled':''}></label>
        <label ${daily?'':'hidden'}>${t('pushTime')}<input required name="daily_at" type="time"
          value="${item?.daily_at||'09:00'}" ${daily?'':'disabled'}></label>
        <label>${t('pushScope')}<select name="scope">${options({alerts:t('alertsOnly'),all:t('allPosts')},item?.alerts_only===false?'all':'alerts')}</select></label>
        <label>${t('pushLocale')}<select name="locale">${options(locales,item?.locale||lang)}</select></label>
      </div>
      <div id="levels" ${item?.alerts_only===false?'hidden':''}>
        <label>${t('allRisks')}</label>
        ${choices('risk_levels',[1,2,3],item?.risk_levels||[1,2,3],'risk')}
        <p>${t('riskHint')}</p>
      </div>
      <div id="dailyOptions">
        ${toggle('ai_daily','aiDaily',ai)}
        <div id="reportFields" ${ai?'':'hidden'}>
          <label ${daily?'hidden':''}>${t('reportTime')}<input required name="report_at" type="time"
            value="${item?.report_at||'09:00'}" ${daily||!ai?'disabled':''}></label>
          <p id="dailyMode">${t(daily?'dailyOnly':'dailyExtra')}</p>
          <p>${esc(engine||t('needModel'))} · ${t('aiDailyHint')}</p>
        </div>
      </div>
      <div id="repeatFields" ${daily||ai?'':'hidden'}>
        <label>${t('repeatDays')}<select name="repeat">${options({allDays:t('allDays'),workdays:t('workdays'),customDays:t('customDays')},repeat)}</select></label>
        <div id="customDays" ${repeat==='customDays'?'':'hidden'}>${choices('weekdays',everyDay,item?.weekdays||everyDay,'day')}</div>
      </div>
      <p id="pushPrivacy">${t('pushPrivacy')}</p>
      ${item?.next_run?`<small>${t('next')} · ${time(item.next_run)} UTC+8</small>`:''}
      ${item?.next_report?`<small>${t('aiDaily')} · ${time(item.next_report)} UTC+8</small>`:''}
      <footer>${item?btn('deletePush','deletePush',null,'danger'):''}
        <button class="primary" ${canSaveKeys||item?'':'disabled'}>${t('save')}</button></footer>
    </form>`)
  }
  function changed(field) {
    const form=field.form
    if(form?.id!=='push') return
    const el=form.elements, daily=el.mode.value==='daily', ai=el.ai_daily.checked
    el.interval_minutes.parentElement.hidden=el.interval_minutes.disabled=el.mode.value!=='interval'
    el.daily_at.parentElement.hidden=el.daily_at.disabled=!daily
    el.report_at.parentElement.hidden=el.report_at.disabled=daily||!ai
    form.querySelector('#reportFields').hidden=!ai
    form.querySelector('#dailyMode').textContent=t(daily?'dailyOnly':'dailyExtra')
    form.querySelector('#repeatFields').hidden=!daily&&!ai
    form.querySelector('#customDays').hidden=el.repeat.value!=='customDays'
    form.querySelector('#levels').hidden=el.scope.value==='all'
    if(field.name==='replace') {
      const group=form.querySelector('fieldset')
      group.hidden=group.disabled=!field.checked
      form.querySelector('[data-action=testPush]').disabled=field.checked
    }
  }
  async function finish() {
    modal.close()
    await refresh()
    toast(t('settingsSaved'))
  }
  async function submit(form,fields) {
    const k=form.dataset.provider, old=saved.channels[k]
    const {mode,scope,locale,enabled,replace,interval_minutes,daily_at,ai_daily,report_at,repeat,...data}=Object.fromEntries(fields)
    delete data.weekdays
    delete data.risk_levels
    const levels=scope==='alerts'?fields.getAll('risk_levels').map(Number):[1,2,3]
    const days=repeat==='workdays'?workdays:repeat==='customDays'&&(daily_at||ai_daily)?fields.getAll('weekdays').map(Number):everyDay
    if(!levels.length||!days.length) throw Error('selectRequired')
    if(ai_daily&&enabled&&!cloud) throw Error('needModel')
    const payload={instant:mode==='instant',risk_levels:levels,weekdays:days,report_at:report_at||null,
      enabled:!!enabled,alerts_only:scope==='alerts',locale,ai_daily:!!(daily_at&&ai_daily),
      interval_minutes:Number(interval_minutes||old?.interval_minutes||60),daily_at:daily_at||null}
    if(!old||replace) payload.credentials=Object.fromEntries(Object.entries(data).filter(([,v])=>v.trim()))
    if(old?.enabled && (replace||!enabled||old.alerts_only!==payload.alerts_only) && !await confirmAction(t('clearPending'))) return
    if(old?.enabled&&enabled&&!replace&&old.alerts_only===payload.alerts_only&&
        ((old.report_at&&!payload.report_at)||old.risk_levels.some(n=>!levels.includes(n)))&&
        !await confirmAction(t('discardFiltered'))) return
    await api(endpoint+'/'+k,'PUT',payload)
    await finish()
  }
  async function remove() {
    if(!await confirmAction(t('deletePushConfirm'))) return
    await api(endpoint+'/'+document.getElementById('push').dataset.provider,'DELETE')
    await finish()
  }
  async function test() {
    const k=document.getElementById('push').dataset.provider
    const result=await api(endpoint+'/'+k+'/test','POST')
    const feedback=modal.querySelector('[role=status]')
    if(feedback) {
      feedback.classList.toggle('testSuccess',result.status==='sent')
      feedback.textContent=t(result.status)
      feedback.scrollIntoView({block:'nearest'})
    }
  }
  return {load,configure,page,choose,chooseSubmit,open,changed,submit,remove,test}
}
