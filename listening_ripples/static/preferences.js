import {confirmAction} from './controls.js'
import {t} from './i18n.js'
import {icon, waves} from './graphics.js'
import {pushSettings} from './push.js'

const docs = {
  douyin:'https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/douyin-search-capability/aweme-dy-video-search/',
  zhihu:'https://developer.zhihu.com/docs?key=zhihu_search',
  xiaohongshu:'https://openaccount.xiaohongshu.com/docs/scope',
  weibo:'https://open.weibo.com/cli/quickstart'
}
const endpoint = '/api/v1/settings'

export function preferences({api,btn,esc,options,badge,modal,dialog,toast,refresh}) {
  let prefs
  const push = pushSettings({api,btn,esc,options,dialog,modal,toast,refresh})
  async function load() {
    const [settings] = await Promise.all([api(endpoint),push.load()])
    prefs = settings
    push.configure(settings)
  }
  function page() {
    const p = prefs
    const dataSources = Object.keys(docs).map(k=>{
      const status = k==='xiaohongshu' && !p.xiaohongshu_ready?'feedMissing':k==='weibo' && !p.weibo_ready ? 'cliMissing'
        :p.personal[k]?'personal':p.defaults[k]?'inherited':'unconfigured'
      const connected = status==='personal'||status==='inherited'
      return `<div class="provider">
        <div class="source">${badge(k)}</div>
        <span class="connection ${connected?'ready':''}"><i class="dot"></i>${t(status)}</span>
        ${btn(k,p.personal[k]?'manage':'configure',null,'configButton')}
      </div>`
    }).join('')
    const modelMode = p.model===null?'default':p.model==='@deepseek'?'deepseek':p.model==='@custom'?'compatible':p.model?'custom':'rules'
    const defaultName=p.default_model||t('localRules')
    const engines={...(p.inherit_server?{default:t('inherit')+' · '+defaultName}:{}),rules:t('localRules'),custom:'Ollama'}
    if(p.llm_urls.length||modelMode==='compatible') engines.compatible=t('compatible')
    if(p.deepseek_model||modelMode==='deepseek') engines.deepseek='DeepSeek · '+(p.deepseek_model||t('unconfigured'))
    return `<div class="preferencePage">
      <div class="prefIntro">${waves()}<h1>${t('settingsTitle')}</h1><p>${t(p.inherit_server?'personalHint':'personalOnlyHint')}</p></div>
      <div class="preferenceGrid">
        <section>
          <article><h3>${icon('sources')}${t('sources')}</h3><p>${t('sourceHint')}</p>
            ${p.can_save_keys?'':`<div class="configNotice">${t('config_key_missing')}</div>`}
            ${dataSources}
            <div class="prefNote">${icon('lock',16)}${t('secretHint')}</div>
          </article>
          <article class="offlineTools"><h3>${icon('file')}${t('offlineTools')}</h3><p>${t('importHint')}</p>
            <div class="tools">${btn('template','template','report')}</div>
          </article>
        </section>
        <section>
        <article>
          <form id="preferences">
            <h3>${icon('model')}${t('analysisSettings')}</h3>
            <label>${t('engine')}<select id="engine" name="engine">
              ${options(engines,modelMode)}
            </select></label>
            <div id="ollamaFields" ${modelMode==='custom'?'':'hidden'}>
              <label>${t('modelName')}
                <input id="modelName" name="modelName" autocomplete="off" maxlength="128" placeholder="qwen3.5:9b" value="${modelMode==='custom'?esc(p.model):''}" ${modelMode==='custom'?'required':'disabled'}>
              </label>
              ${btn('models','listModels','refresh','link')}
              <div id="modelStatus" role="status"></div>
            </div>
            <fieldset id="llmFields" ${modelMode==='compatible'?'':'hidden disabled'}>
              <label>${t('llmEndpoint')}<select name="base_url">${options({'':t('selectService'),...Object.fromEntries(p.llm_urls.map(url=>[url,url]))},p.llm?.base_url||'')}</select></label>
              <label>${t('llmModel')}<input name="llmModel" value="${esc(p.llm?.model||'')}" required maxlength="128" placeholder="${t('llmModel')}" autocomplete="off"></label>
              <label>API Key<input type="password" name="api_key" autocomplete="new-password" maxlength="4096" placeholder="${p.llm?t('savedKey'):''}" ${p.llm?'':'required'}></label>
              ${p.llm?btn('removeModel','removeKey',null,'danger'):''}
              <p>${t('compatibleHint')}</p>
              ${p.can_save_keys?'':`<p class="configNotice">${t('config_key_missing')}</p>`}
            </fieldset>
            <p id="analysisHint" ${modelMode==='compatible'?'hidden':''}>${t(modelMode==='deepseek'?'deepseekHint':'analysisHint')}</p>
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
        <article class="embeddingCard">
          <div class="panelHead"><h3>${icon('embedding')}${t('embeddingTitle')}</h3>
            <span class="connection ${p.semantic?'ready':''}"><i class="dot"></i>${t(p.semantic?'groupOn':p.embedding_model?'groupOff':'unconfigured')}</span>
          </div>
          <p>${t('embeddingHint')}</p>
          <div class="provider">
            <div class="embeddingState">${p.embedding_model?
              `<strong>${esc(p.embedding_model)}</strong><small>${t(p.embedding?'personal':'inherited')} · ${t('dimensionsCount',p.embedding_dimensions)}</small>`
              :t(p.embedding_saved?'embedding_failed':'embeddingSetup')}</div>
            ${btn('embedding',p.embedding_saved||p.embedding_model?'manageEmbedding':'configureEmbedding',null,'configButton')}
          </div>
        </article>
        </section>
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
      :credential('value',k==='zhihu'?'Access Secret':k==='xiaohongshu'?'Access Token':'Weibo CLI Token')
    dialog(k,`<p>${t(k+'Help')}</p>
      <a target="_blank" rel="noopener noreferrer" href="${docs[k]}">${t('officialDocs')} ↗</a>
      ${k==='douyin'?` · <a target="_blank" rel="noopener noreferrer" href="https://developer.open-douyin.com/docs/resource/zh-CN/dop/ability/search-management/item-search">${t('douyinTerms')} ↗</a>`:''}
      ${k==='xiaohongshu'&&!prefs.xiaohongshu_ready?`<div class="configNotice">${t('feedHint')}</div>`:''}
      ${k==='weibo'&&!prefs.weibo_ready?`<div class="configNotice">${t('weiboMissing')}</div>`:''}
      ${saved?`<div class="savedNote">${t('replaceHint')}</div>`:''}
      ${k==='douyin'&&saved?`<div id="douyinProbe">
        ${btn('testDouyin','testDouyin','refresh','link')}
        <p>${t('douyinProbeHint')}</p><div aria-live="polite"></div>
      </div>`:''}
      <form id="credentials" data-provider="${k}" autocomplete="off">
        ${fields}
        <footer>${saved?btn('removeKey','removeKey',null,'danger'):''}
        <button class="primary" ${prefs.can_save_keys?'':'disabled'}>${t(saved?'replaceKey':'save')}</button></footer>
      </form>`)
  }

  function embedding() {
    const p=prefs, item=p.embedding
    const shared=!p.embedding_saved && p.embedding_model
    const endpoints=Object.fromEntries(p.embedding_urls.map(url=>[url,url]))
    const savedHere=item && p.embedding_urls.includes(item.base_url)
    dialog('embeddingTitle',`<form id="embeddingSettings" autocomplete="off">
      ${shared?`<label>${t('embeddingSource')}<select name="embedSource">
        ${options({shared:t('inherited')+' · '+shared,own:t('ownModel')},'shared')}</select></label>`:''}
      <fieldset ${shared?'hidden disabled':''}>
        ${p.can_save_keys?'':`<div class="configNotice">${t('config_key_missing')}</div>`}
        <label>${t('embeddingEndpoint')}<select name="vectorURL">${options({'':t('selectService'),...endpoints},savedHere?item.base_url:'')}</select></label>
        <label>${t('llmModel')}<input name="vectorModel" value="${esc(item?.model||'')}" required maxlength="128" placeholder="text-embedding-v4" autocomplete="off"></label>
        <label>${t('dimensions')}<input name="dimensions" value="${item?.dimensions||''}" type="number" min="1" max="4096" step="1" required placeholder="1024"></label>
        <label>API Key<input type="password" name="vectorKey" autocomplete="new-password" maxlength="4096"
          placeholder="${savedHere?t('savedKey'):''}" ${savedHere?'':'required'}></label>
        <div class="probe">${btn('testEmbedding','testEmbedding','refresh','link')}<small>${t('probeHint')}</small></div>
      </fieldset>
      <label class="toggle semanticToggle">${t('groupEvents')}
        <span class="switch"><input name="semantic" type="checkbox" role="switch" ${p.semantic?'checked':''}><span></span></span></label>
      <p>${t('semanticHint')}</p>
      <footer>${p.embedding_saved?btn('removeEmbedding','removeKey',null,'danger'):''}
        <button class="primary">${t('save')}</button></footer>
    </form>`)
  }
  function embeddingData(fields) {
    const config={base_url:fields.get('vectorURL'),model:fields.get('vectorModel').trim(),dimensions:Number(fields.get('dimensions'))}
    if(!config.base_url) throw Error('selectService')
    const key=fields.get('vectorKey')
    if(key) config.api_key=key
    return config
  }
  async function testDouyin() {
    const probe=document.getElementById('douyinProbe')
    const button=probe.querySelector('button')
    const feedback=probe.querySelector('[aria-live]')
    button.disabled=true
    feedback.className=''
    feedback.textContent=t('running')
    try {
      const result=await api(endpoint+'/douyin/test','POST')
      const ok=result.status==='ok'
      feedback.className=ok?'positive':'warn'
      feedback.textContent=ok?t('douyinOk',result.received):t(result.status)
    } catch(e) {
      feedback.textContent=''
      throw e
    } finally {
      button.disabled=false
    }
  }
  async function testEmbedding() {
    const form=document.getElementById('embeddingSettings')
    if(!form.reportValidity()) return
    const payload=embeddingData(new FormData(form))
    const result=await api(endpoint+'/embedding/test','POST',payload)
    if(!form.isConnected) return
    toast(t('embeddingOk',result.dimensions))
    const feedback=modal.querySelector('[role=status]')
    feedback.classList.add('testSuccess')
    feedback.scrollIntoView({block:'nearest'})
  }
  async function removeEmbedding() {
    if(await confirmAction(t('removeEmbeddingHint'))) await save({embedding:null,semantic:false})
  }
  function changed(field) {
    if(field.form?.id==='embeddingSettings'){
      const form=field.form
      if(field.name==='embedSource'){
        const group=form.querySelector('fieldset')
        group.disabled=group.hidden=field.value==='shared'
      }
      if(field.name==='vectorURL'){
        form.elements.vectorKey.required=field.value!==prefs.embedding?.base_url
        form.elements.vectorKey.value=''
      }
      if(field.name!=='semantic') toast('')
    }
    push.changed(field)
    if (field.id==='authMode') {
      const token = field.value==='token'
      const one=document.getElementById('dyToken'), pair=document.getElementById('dyPair')
      one.hidden = one.disabled = !token
      pair.hidden = pair.disabled = token
    }
    if(field.name==='base_url') {
      field.form.elements.api_key.required=field.value!==prefs.llm?.base_url
      field.form.elements.api_key.value=''
    }
    if(field.id==='engine') {
      const llm=document.getElementById('llmFields')
      llm.hidden=llm.disabled=field.value!=='compatible'
      document.getElementById('analysisHint').hidden=!llm.hidden
      const active = field.value==='custom'
      document.getElementById('analysisHint').textContent=t(field.value==='deepseek'?'deepseekHint':'analysisHint')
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
  async function removeModel() {
    if(await confirmAction(t('removeModelHint'))) await save({llm:null})
  }
  async function remove() {
    const k=document.getElementById('credentials').dataset.provider
    if(await confirmAction(t(prefs.inherit_server?'removeHint':'removePersonalHint'))) await save({[k]:null})
  }
  async function submit(form, fields) {
    const {engine,modelName,scheduled,authMode,...values}=Object.fromEntries(fields)
    if(form.id==='embeddingSettings'){
      const update={semantic:fields.has('semantic')}
      if(fields.get('embedSource')!=='shared') update.embedding=embeddingData(fields)
      return save(update)
    }
    if(form.id==='preferences'){
      if(engine==='compatible'){
        if(!values.base_url) throw Error('selectService')
        const llm={base_url:values.base_url,model:values.llmModel.trim()}
        if(values.api_key) llm.api_key=values.api_key
        return save({model:'@custom',llm,scheduled:!!scheduled})
      }
      const model=engine==='default'?null:engine==='rules'?'':engine==='deepseek'?'@deepseek':modelName.trim()
      if(engine==='custom'&&!model) return toast(t('invalid_settings'))
      return save({model,scheduled:!!scheduled})
    }
    const key=form.dataset.provider
    return save({[key]:key==='douyin'?values:values.value})
  }
  return {load,page,provider,changed,submit,remove,removeModel,models,push,embedding,testDouyin,testEmbedding,removeEmbedding}
}
