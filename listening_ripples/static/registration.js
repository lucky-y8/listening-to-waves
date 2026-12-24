import {lang,t} from './i18n.js'

// Only countdowns live in memory. The server enforces the limits across tabs.
const deadlines=new Map()
let timer

export function verificationField() {
  return `<label for="signupCode">${t('signupEmailCode')}</label>
    <div class="verificationRow">
      <input id="signupCode" name="email_code" type="text" inputmode="numeric" autocomplete="one-time-code"
        pattern="[0-9]{6}" maxlength="6" placeholder="······" aria-describedby="mailNote" required>
      <button type="button" id="sendEmailCode">${t('sendEmailCode')}</button>
    </div>
    <small id="mailNote" role="status">${t('mailHint')}</small>`
}

export function mailNotice(key,failed=false) {
  const note=document.getElementById('mailNote')
  if(!note)return
  note.textContent=t(key)
  note.classList.toggle('mailError',failed)
}

export function bindVerification(form,api,handle) {
  clearTimeout(timer)
  const {email,invite,email_code:code}=form.elements
  if(!code)return
  const button=form.querySelector('#sendEmailCode')
  const key=()=>email.value.trim().toLowerCase()
  function countdown() {
    clearTimeout(timer)
    if(!form.isConnected)return
    const deadline=deadlines.get(key())
    const wait=Math.ceil(((deadline||0)-Date.now())/1000)
    button.disabled=wait>0
    button.textContent=wait>0?t('mailRetry',wait):t(deadline?'resendEmailCode':'sendEmailCode')
    if(wait>0)timer=setTimeout(countdown,500)
  }
  function changed() {
    code.value=''
    mailNotice('mailHint')
    countdown()
  }
  email.addEventListener('input',changed)
  invite?.addEventListener('input',changed)
  button.onclick=()=>handle(async()=>{
    if(!email.reportValidity()||(invite&&!invite.reportValidity()))return
    const target=key()
    const request={email:email.value,locale:lang,invitation_code:invite?.value.trim()}
    button.disabled=true
    button.textContent=t('sendingEmailCode')
    const current=()=>form.isConnected&&key()===target&&invite?.value.trim()===request.invitation_code
    try {
      const res=await api('/api/v1/users/registration-code','POST',request)
      deadlines.set(target,Date.now()+res.retry_after*1000)
      if(current()){
        code.value=''
        mailNotice('mailSent')
        code.focus()
      }
    }catch(e){
      if(e.retryAfter)deadlines.set(target,Date.now()+e.retryAfter*1000)
      if(current())mailNotice(e.message?.match(/^[a-z_]+$/i)?e.message:'failed',true)
    }finally{
      if(form.isConnected)countdown()
    }
  })
  countdown()
}
