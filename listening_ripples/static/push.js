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

export function pushSettings({api,btn,options,dialog,modal,toast,refresh}) {
  let saved, canSaveKeys
  async function load() {
    saved = await api(endpoint)
  }
  function page({scheduler_available:scheduler, can_save_keys}) {
    canSaveKeys=can_save_keys
    const rows = Object.keys(channels).map(k=>{
      const item=saved.channels[k]
      const active=item?.enabled && scheduler
      const state=!item?'unconfigured':!active?'pushOff':item.daily_at?
        t('pushDaily')+' '+item.daily_at:t('everyMinutes',item.interval_minutes)
      const failed=item?.status && !['sent','no_updates'].includes(item.status)
      return `<div class="provider">
        <div><div class="source">${t(label(k))}</div>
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
  function open(k) {
    const item=saved.channels[k]
    const daily=!!item?.daily_at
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
          ${options({interval:t('pushInterval'),daily:t('pushDaily')},daily?'daily':'interval')}</select></label>
        <label ${daily?'hidden':''}>${t('pushMinutes')}<input required name="interval_minutes" type="number"
          min="15" max="1440" value="${item?.interval_minutes||60}" ${daily?'disabled':''}></label>
        <label ${daily?'':'hidden'}>${t('pushTime')}<input required name="daily_at" type="time"
          value="${item?.daily_at||'09:00'}" ${daily?'':'disabled'}></label>
        <label>${t('pushScope')}<select name="scope">${options({alerts:t('alertsOnly'),all:t('allPosts')},item?.alerts_only===false?'all':'alerts')}</select></label>
        <label>${t('pushLocale')}<select name="locale">${options(locales,item?.locale||lang)}</select></label>
      </div>
      <p>${t('pushPrivacy')}</p>
      ${item?.next_run?`<small>${t('next')} · ${time(item.next_run)} UTC+8</small>`:''}
      <footer>${item?btn('deletePush','deletePush',null,'danger'):''}
        <button class="primary" ${canSaveKeys||item?'':'disabled'}>${t('save')}</button></footer>
    </form>`)
  }
  function changed(field) {
    const form=field.form
    if(form?.id!=='push') return
    if(field.name==='mode') {
      for(const key of ['interval_minutes','daily_at']) {
        const input=form.elements[key]
        input.parentElement.hidden=input.disabled=(key==='daily_at')!==(field.value==='daily')
      }
    }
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
    const {mode,scope,locale,enabled,replace,interval_minutes,daily_at,...data}=Object.fromEntries(fields)
    const payload={enabled:!!enabled,alerts_only:scope==='alerts',locale,
      interval_minutes:Number(interval_minutes||old?.interval_minutes||60),daily_at:daily_at||null}
    if(!old||replace) payload.credentials=Object.fromEntries(Object.entries(data).filter(([,v])=>v.trim()))
    if(old?.enabled && (replace||!enabled||old.alerts_only!==payload.alerts_only) && !confirm(t('clearPending'))) return
    await api(endpoint+'/'+k,'PUT',payload)
    await finish()
  }
  async function remove() {
    if(!confirm(t('deletePushConfirm'))) return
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
  return {load,page,open,changed,submit,remove,test}
}
