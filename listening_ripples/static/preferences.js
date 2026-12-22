import {t} from './i18n.js'
import {icon, waves} from './graphics.js'
import {pushSettings} from './push.js'

const docs = {
  douyin:'https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/douyin-search-capability/aweme-dy-video-search/',
  zhihu:'https://developer.zhihu.com/docs?key=zhihu_search',
  weibo:'https://open.weibo.com/cli/quickstart'
}
const endpoint = '/api/v1/settings'

export function preferences({api,btn,esc,options,badge,modal,dialog,toast,refresh}) {
  let prefs
  const push = pushSettings({api,btn,options,dialog,modal,toast,refresh})
  async function load() {
    const [settings] = await Promise.all([api(endpoint),push.load()])
    prefs = settings
  }
  function page() {
    const p = prefs
    const dataSources = Object.keys(docs).map(k=>{
      const status = k==='weibo' && !p.defaults.weibo ? 'cliMissing'
        :p.personal[k]?'personal':p.defaults[k]?'inherited':'unconfigured'
      const connected = status==='personal'||status==='inherited'
      return `<div class="provider">
        <div class="source">${badge(k)}</div>
        <span class="connection ${connected?'ready':''}"><i class="dot"></i>${t(status)}</span>
        ${btn(k,p.personal[k]?'manage':'configure',null,'configButton')}
      </div>`
    }).join('')
    const modelMode = p.model===null?'default':p.model?'custom':'rules'
    const defaultName=p.default_model||t('localRules')
    return `<div class="preferencePage">
      <div class="prefIntro">${waves()}<h1>${t('settingsTitle')}</h1><p>${t('personalHint')}</p></div>
      <div class="preferenceGrid">
        <section>
          <article><h3>${icon('sources')}${t('sources')}</h3><p>${t('sourceHint')}</p>
            ${p.can_save_keys?'':`<div class="configNotice">${t('config_key_missing')}</div>`}
            ${dataSources}
            <div class="prefNote">${icon('lock',16)}${t('secretHint')}</div>
          </article>
          <article><h3>${icon('file')}${t('offlineTools')}</h3><p>${t('importHint')}</p>
            <div class="tools">${btn('demo','example','overview')}${btn('template','template','report')}</div>
          </article>
        </section>
        <article>
          <form id="preferences">
            <h3>${icon('model')}${t('analysisSettings')}</h3>
            <label>${t('engine')}<select id="engine" name="engine">
              ${options({default:t('inherit')+' · '+defaultName,rules:t('localRules'),custom:'Ollama'},modelMode)}
            </select></label>
            <div id="ollamaFields" ${modelMode==='custom'?'':'hidden'}>
              <label>${t('modelName')}
                <input id="modelName" name="modelName" autocomplete="off" maxlength="128" placeholder="qwen3.5:9b" value="${esc(p.model)}" ${modelMode==='custom'?'required':'disabled'}>
              </label>
              ${btn('models','listModels','refresh','link')}
              <div id="modelStatus" role="status"></div>
            </div>
            <p>${t('analysisHint')}</p>
            <div class="scheduleRow">
              <h3>${icon('timer')}${t('scheduleSettings')}</h3>
              <label class="switch">
                <input type="checkbox" role="switch" aria-label="${t('scheduleSettings')}" name="scheduled" ${p.scheduled?'checked':''}>
                <span></span>
              </label>
            </div>
            <p>${t('scheduleHint')}</p>
            ${p.scheduler_available?'':`<div class="configNotice">${t('paused')}</div>`}
            <button class="primary">${t('save')}</button>
          </form>
        </article>
        ${push.page(p)}
      </div></div>`
  }

  function credential(name, label, hint='') {
    return `<label>${label}<input required type="password" name="${name}" maxlength="4096" autocomplete="new-password" spellcheck="false" placeholder="${hint}"></label>`
  }
  function provider(k) {
    const saved=prefs.personal[k]
    const fields = k==='douyin'?`
      <label>${t('deviceId')}<input name="device_id" inputmode="numeric" autocomplete="off" pattern="[1-9][0-9]{0,18}" required maxlength="19"></label>
      <label>${t('authMode')}<select id="authMode" name="authMode">
        ${options({token:'Client Token',pair:'Client Key + Client Secret'},'token')}
      </select></label>
      <fieldset id="dyToken">${credential('token','Client Token')}</fieldset>
      <fieldset id="dyPair" hidden disabled>${credential('client_key','Client Key')}${credential('client_secret','Client Secret')}</fieldset>`
      :credential('value',k==='zhihu'?'Access Secret':'Weibo CLI Token')
    dialog(k,`<p>${t(k+'Help')}</p>
      <a target="_blank" rel="noopener noreferrer" href="${docs[k]}">${t('officialDocs')} ↗</a>
      ${k==='weibo'&&!prefs.defaults.weibo?`<div class="configNotice">${t('weiboMissing')}</div>`:''}
      ${saved?`<div class="savedNote">${t('replaceHint')}</div>`:''}
      <form id="credentials" data-provider="${k}" autocomplete="off">
        ${fields}
        <footer>${saved?btn('removeKey','removeKey',null,'danger'):''}
        <button class="primary" ${prefs.can_save_keys?'':'disabled'}>${t(saved?'replaceKey':'save')}</button></footer>
      </form>`)
  }

  function changed(field) {
    push.changed(field)
    if (field.id==='authMode') {
      const token = field.value==='token'
      const one=document.getElementById('dyToken'), pair=document.getElementById('dyPair')
      one.hidden = one.disabled = !token
      pair.hidden = pair.disabled = token
    }
    if(field.id==='engine') {
      const active = field.value==='custom'
      document.getElementById('ollamaFields').hidden=!active
      const input=document.getElementById('modelName')
      input.required=active
      input.disabled=!active
    }
  }
  async function models() {
    const el=document.getElementById('modelStatus')
    const names=await api(endpoint+'/models')
    el.replaceChildren()
    if(!names.length) el.textContent=t('noModels')
    for(const name of names) {
      const b=document.createElement('button')
      b.type='button'
      b.textContent=name
      b.onclick=()=>{document.getElementById('modelName').value=name}
      el.append(b)
    }
  }
  async function save(update) {
    prefs=await api(endpoint,'PATCH',update)
    if(modal.open) modal.close()
    await refresh()
    toast(t('settingsSaved'))
  }
  async function remove() {
    const k=document.getElementById('credentials').dataset.provider
    if(confirm(t('removeHint'))) await save({[k]:null})
  }
  async function submit(form, fields) {
    const {engine,modelName,scheduled,authMode,...values}=Object.fromEntries(fields)
    if(form.id==='preferences'){
      const model=engine==='default'?null:engine==='rules'?'':modelName.trim()
      if(engine==='custom'&&!model) return toast(t('invalid_settings'))
      return save({model,scheduled:!!scheduled})
    }
    const key=form.dataset.provider
    return save({[key]:key==='douyin'?values:values.value})
  }
  return {load,page,provider,changed,submit,remove,models,push}
}
