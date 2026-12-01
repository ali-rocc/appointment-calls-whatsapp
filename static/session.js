'use strict';
(() => {
  const originalFetch=window.fetch.bind(window);
  window.fetch=async(...args)=>{const response=await originalFetch(...args);if(response.status===401)location.assign('/login');else if(response.status===403){try{if((await response.clone().json()).error==='password_change_required')location.assign('/account');}catch{}}return response;};
  let state,lastActivity=0;
  const header=document.querySelector('.app-header');
  if(header){
    const measureHeader=()=>document.documentElement.style.setProperty('--app-header-height',Math.ceil(header.getBoundingClientRect().height)+'px');
    measureHeader();
    new ResizeObserver(measureHeader).observe(header);
  }
  const ar=()=>document.documentElement.lang==='ar';
  function labels(){const user=document.getElementById('signed-in-user');if(user&&state?.user)user.textContent=state.user.display_name;const out=document.getElementById('sign-out');if(out)out.textContent=ar()?'تسجيل الخروج':'Sign out';const account=document.getElementById('my-account');if(account)account.textContent=ar()?'كلمة المرور':'Password';const settings=document.getElementById('operator-settings-link');if(settings)settings.textContent=ar()?'الإعدادات':'Settings';document.querySelectorAll('[data-admin-only]').forEach(n=>n.classList.toggle('hidden',state?.user?.role!=='admin'));}
  async function init(){state=await(await fetch('/api/auth/state')).json();if(!state.user){location.assign('/login');return;}labels();document.getElementById('sign-out')?.addEventListener('click',async()=>{await fetch('/api/auth/logout',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':state.csrf},body:'{}'});location.assign('/login');});new MutationObserver(labels).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
    for(const event of ['pointerdown','keydown'])document.addEventListener(event,()=>{if(Date.now()-lastActivity<60000)return;lastActivity=Date.now();fetch('/api/auth/activity',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':state.csrf},body:'{}'}).catch(()=>{});});
  }
  init().catch(()=>{});
})();
