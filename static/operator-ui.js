'use strict';
(() => {
  let language = localStorage.getItem('appointment-ui-language') || 'ar', state, csrf;
  let settingsData = {users:[],audit:[],operation:null}, settingsView = 'operation', addingUser = false;
  const $ = id => document.getElementById(id);
  const words = {
    brand:['اتصالات المواعيد','Appointment Calls'],navAppointments:['المواعيد','Appointments'],navCalling:['التسجيلات والاتصال','Recordings & calls'],navResults:['النتائج والمتابعة','Follow-up'],navWhatsapp:['واتساب','WhatsApp'],
    adminWorkspace:['إدارة العيادة','CLINIC ADMINISTRATION'],
    operationHint:['اختر الأرقام التي يمكن للتطبيق التواصل معها.','Choose who the app can contact.'],pilotShort:['الأرقام المعتمدة فقط','Approved staff numbers only'],liveShort:['الاتصال بالمواعيد المعتمدة','Contact approved patient appointments'],
    currentMode:['الوضع الحالي','Current mode'],saveChanges:['حفظ التغييرات','Save changes'],saveHint:['تُطبق التغييرات عند الحفظ.','Changes take effect when you save.'],
    cancel:['إلغاء','Cancel'],manageUser:['إدارة الحساب','Manage account'],searchStaff:['ابحث بالاسم أو اسم المستخدم','Search name or username'],noStaffMatches:['لا توجد حسابات تطابق البحث.','No staff accounts match your search.'],accounts:['حسابات','accounts'],
    connectionsHint:['افتح الإعدادات التي تريد تعديلها.','Open the setup you want to change.'],callSetupHint:['بيانات مقسم وتجربة اتصال على رقم الموظف.','Maqsam credentials and staff-phone tests.'],messageSetupHint:['اسم العيادة والأصوات وأسماء الأطباء.','Clinic name, voices and doctor names.'],whatsappSetupHint:['ربط كرزون والقوالب واختبار الرسائل.','Karzoun connection, templates and message tests.'],
    auditHint:['آخر التغييرات ومن قام بها.','Recent changes and who made them.'],noActivity:['لا توجد إجراءات محفوظة بعد.','No recorded activity yet.'],
    application:['التطبيق','Application'],closeApp:['إغلاق التطبيق','Close application'],closeHint:['يوقف الاتصالات والتذكيرات المجدولة حتى تشغيل التطبيق مجدداً.','Stops scheduled calls and reminders until the app is started again.'],closeConfirm:['إغلاق التطبيق وإيقاف العمل في الخلفية؟','Close the application and stop background workers?'],appClosed:['تم إغلاق التطبيق','Application closed'],closeTab:['يمكنك إغلاق علامة التبويب الآن.','You can close this browser tab.'],
    today:['اليوم','Today'], settings:['الإعدادات','Settings'], displayName:['اسم الموظف','Staff name'], username:['اسم المستخدم','Username'],
    password:['كلمة المرور','Password'], currentPassword:['كلمة المرور الحالية','Current password'], passwordHint:['استخدم 12 إلى 128 حرفاً لكلمة مرور جديدة.','Use 12–128 characters for a new password.'],
    login:['تسجيل الدخول','Sign in'], bootstrap:['إنشاء حساب المدير','Create administrator account'], change:['تغيير كلمة المرور','Change password'],
    loginHint:['سجّل الدخول بحسابك لمتابعة المواعيد.','Sign in with your account to manage appointments.'], bootstrapHint:['أنشئ حساب المدير الأول، ثم أضف حساباً لكل موظف من الإعدادات.','Create the first administrator, then add each staff account in Settings.'],
    local_setup_required:['يجب إنشاء حساب المدير أولاً من جهاز تشغيل التطبيق، ثم يمكنك تسجيل الدخول من هنا.','Create the first administrator on the server PC, then sign in here.'],
    changeHint:['بعد التغيير، سجّل الدخول مجدداً بكلمة المرور الجديدة.','After changing your password, sign in again with the new password.'],
    password_length:['كلمة المرور يجب أن تكون من 12 إلى 128 حرفاً.','Password must have 12–128 characters.'], invalid_login:['اسم المستخدم أو كلمة المرور غير صحيحة، أو الحساب معطّل.','Incorrect username/password or disabled account.'], login_locked:['محاولات كثيرة. انتظر خمس دقائق ثم حاول مجدداً.','Too many attempts. Wait five minutes and try again.'],
    password_unchanged:['اختر كلمة مرور مختلفة عن الحالية.','Choose a password different from the current one.'],
    invalid_username:['استخدم 3 إلى 64 حرفاً إنجليزياً أو رقماً أو . أو _ أو - لاسم المستخدم.','Use 3–64 letters, digits, periods, underscores or hyphens for the username.'], invalid_user:['تحقق من الاسم والصلاحية.','Check the name and role.'], username_exists:['اسم المستخدم موجود بالفعل.','This username already exists.'], last_admin_required:['يجب الإبقاء على مدير فعّال واحد على الأقل.','Keep at least one active administrator.'],
    operation:['وضع التشغيل','Operation mode'], mode:['الوضع','Mode'], pilot:["اختبار الموظفين", "Staff testing"], live:["اتصالات المرضى", "Patient operation"], pilotHint:["رقم في كل سطر مع رمز الدولة. يقتصر الاختبار على هذه الأرقام وخمسة مواعيد لكل قائمة، للمكالمات وواتساب.", "One number per line, with country code. Testing allows these numbers and five appointments per batch, for calls and WhatsApp."],
    staffPhones:["أرقام الاختبار المعتمدة", "Approved test numbers"], liveReview:['تحققت من الاختبار والقالب والأرقام، وأوافق على اتصالات المرضى الفعلية.','I verified the pilot, template and recipients, and approve real patient operation.'], live_review_required:['راجع اختبار الموظفين وحدد الموافقة قبل تفعيل اتصالات المرضى.','Review the staff pilot and check approval before enabling patient operation.'],
    save:['حفظ','Save'], saved:['تم الحفظ','Saved'], users:['حسابات الموظفين','Staff accounts'], addUser:["إضافة موظف", "Add staff"], role:['الصلاحية','Role'], staff:['موظف استقبال','Reception staff'], admin:['مدير','Administrator'], temporaryPassword:['كلمة مرور مؤقتة','Temporary password'], resetHint:['يلزم تغيير كلمة المرور المؤقتة عند أول دخول.','Temporary passwords must be changed on first sign-in.'], active:['فعّال','Active'], disabled:['معطّل','Disabled'], disable:['تعطيل الحساب','Disable account'], enable:['تفعيل الحساب','Enable account'], reset:['تعيين كلمة مرور مؤقتة','Set temporary password'], connections:['الاتصال والرسائل','Connections and messages'], callSetup:["ربط المكالمات", "Call connection"], messageSetup:["إعدادات الرسائل", "Message settings"], whatsappSetup:["إعداد واتساب", "WhatsApp setup"], audit:['سجل الإجراءات','Action history'], network:['تعذر الاتصال. حدّث الصفحة وحاول مجدداً.','Could not connect. Refresh and try again.']
  };
  const t = key => (words[key] || [key,key])[language === 'ar' ? 0 : 1];
  const node = (tag, text, cls) => {const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
  function translate(){
    document.documentElement.lang=language;document.documentElement.dir=language==='ar'?'rtl':'ltr';
    document.querySelectorAll('.brand-logo').forEach(logo=>{
      logo.setAttribute('src',language==='ar'?'/static/appointment-calls-logo-ar.svg':'/static/appointment-calls-logo.svg');
      logo.setAttribute('alt',language==='ar'?'اتصالات المواعيد':'Appointment Calls');
    });
    document.querySelector('link[rel="icon"]')?.setAttribute('href',language==='ar'?'/static/appointment-calls-icon-ar.svg':'/static/appointment-calls-icon.svg');
    document.querySelectorAll('[data-text]').forEach(n=>n.textContent=t(n.dataset.text));
    document.querySelectorAll('[data-placeholder]').forEach(n=>n.placeholder=t(n.dataset.placeholder));
    $('language-toggle').textContent=language==='ar'?'English':'العربية';
    if(document.body.dataset.page==='account')document.title=t(location.pathname==='/account'?'change':'login')+' · '+t('brand');
    if(state && document.body.dataset.page==='account')account();
    if(document.body.dataset.page==='settings'){document.title=t('settings')+' · '+t('brand');renderSettingsStatus();syncMode();}
  }
  function labelNode(tag,key,cls){const element=node(tag,t(key),cls);element.dataset.text=key;return element;}
  function showSettings(hash,focus=false){
    const name=hash.replace(/^#/,'');settingsView=['operation','users','connections','audit','application'].includes(name)?name:'operation';
    document.querySelectorAll('[data-settings-panel]').forEach(panel=>panel.classList.toggle('hidden',panel.dataset.settingsPanel!==settingsView));
    document.querySelectorAll('[data-settings-link]').forEach(link=>{if(link.dataset.settingsLink===settingsView)link.setAttribute('aria-current','location');else link.removeAttribute('aria-current');});
    if(focus)$(settingsView).querySelector('h2')?.focus({preventScroll:true});
  }
  function setAddUserOpen(open){addingUser=open;$('new-user-panel').classList.toggle('hidden',!open);$('add-user-toggle').setAttribute('aria-expanded',String(open));if(open)$('new-name').focus();}
  function syncMode(){
    const mode=$('operation-mode').value||'pilot';
    document.querySelectorAll('[data-operation-mode]').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.operationMode===mode)));
    $('pilot-options').classList.toggle('hidden',mode!=='pilot');$('live-approval').classList.toggle('hidden',mode!=='live');$('live-reviewed').required=mode==='live';
  }
  function renderSettingsStatus(){
    $('operation-current').textContent=settingsData.operation?t('currentMode')+': '+t(settingsData.operation.mode):'';
    $('user-count').textContent=settingsData.users.length+' '+t('accounts');
  }
  function filterUsers(){
    const query=$('staff-search').value.trim().toLocaleLowerCase();let visible=0;
    for(const item of $('user-list').children){const match=item.dataset.search.includes(query);item.classList.toggle('hidden',!match);if(match)visible++;}
    $('staff-empty').classList.toggle('hidden',visible>0);
  }
  function notice(text,bad=false){$('notice').textContent=text;$('notice').className='notice'+(bad?' bad':'');}
  async function api(path,body){const response=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(body)});const data=await response.json();if(!response.ok)throw new Error(t(data.error));return data;}
  async function action(form,task){const buttons=[...form.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);try{await task();}catch(e){notice(e.message,true);}finally{buttons.forEach(b=>b.disabled=false);}}
  function account(){const changing=location.pathname==='/account';const creating=!state.configured;const localSetup=creating&&state.bootstrap_allowed===false;const key=changing?'change':creating?'bootstrap':'login';$('account-title').textContent=t(key);$('account-hint').textContent=t(localSetup?'local_setup_required':key+'Hint');$('account-form').classList.toggle('hidden',localSetup);$('account-submit').textContent=t(key);$('name-label').classList.toggle('hidden',!creating||changing);$('display-name').required=creating&&!changing;$('username-label').classList.toggle('hidden',changing);$('username').required=!changing;$('current-label').classList.toggle('hidden',!changing);$('current-password').required=changing;$('password').minLength=changing||creating?12:1;$('password').autocomplete=changing||creating?'new-password':'current-password';$('password-hint').classList.toggle('hidden',!changing&&!creating);$('return-home').classList.toggle('hidden',!changing||Boolean(state.user?.must_change));}
  async function refreshSettings(loadOperation=false){
    const [users,data]=await Promise.all([api('/api/users'),api('/api/operator/settings')]);
    settingsData={users:users.users,...data};
    if(loadOperation){$('operation-mode').value=data.operation.mode;$('staff-phones').value=data.operation.phones.join('\n');$('live-reviewed').checked=false;}
    const opened=new Set([...$('user-list').querySelectorAll('details[open]')].map(item=>item.dataset.user));
    $('user-list').replaceChildren(...users.users.map(user=>{
      const item=node('article',undefined,'staff-row');item.dataset.search=(user.display_name+' '+user.username).toLocaleLowerCase();
      const head=node('div',undefined,'result-heading'),identity=node('div');
      identity.append(node('strong',user.display_name),node('p',user.username,'small'));
      const badges=node('div',undefined,'staff-badges');badges.append(labelNode('span',user.role,'pill'),labelNode('span',user.active?'active':'disabled','pill'+(user.active?'':' bad')));
      head.append(identity,badges);item.append(head);
      const details=node('details',undefined,'staff-management');details.dataset.user=user.id;details.open=opened.has(user.id);details.append(labelNode('summary','manageUser'));
      const body=node('div',undefined,'settings-editor'),row=node('form',undefined,'action-row'),roleLabel=node('label'),role=node('select');
      roleLabel.append(labelNode('span','role'),role);role.setAttribute('aria-label',t('role')+' · '+user.display_name);
      for(const value of ['staff','admin']){const option=labelNode('option',value);option.value=value;role.append(option);}role.value=user.role;
      const save=labelNode('button','save','secondary');save.type='submit';row.append(roleLabel,save);
      row.addEventListener('submit',e=>{e.preventDefault();action(row,async()=>{await api('/api/users/'+user.id,{role:role.value});await refreshSettings();notice(t('saved'));});});
      const active=labelNode('button',user.active?'disable':'enable','quiet');active.type='button';
      active.addEventListener('click',()=>action(row,async()=>{await api('/api/users/'+user.id,{active:!user.active});await refreshSettings();notice(t('saved'));}));row.append(active);body.append(row);
      const form=node('form',undefined,'password-reset'),label=node('label'),password=node('input');
      label.append(labelNode('span','temporaryPassword'),password);password.type='password';password.required=true;password.minLength=12;password.maxLength=128;password.autocomplete='new-password';
      const button=labelNode('button','reset','secondary');button.type='submit';form.append(label,button);
      form.addEventListener('submit',e=>{e.preventDefault();action(form,async()=>{await api('/api/users/'+user.id,{password:password.value});password.value='';await refreshSettings();notice(t('saved'));});});
      body.append(form);details.append(body);item.append(details);return item;
    }));
    $('audit-list').replaceChildren(...data.audit.map(a=>{
      const row=node('div',undefined,'audit-row'),identity=node('div');identity.append(node('strong',a.actor),node('p',a.action+' · '+a.target,'small'));
      row.append(node('time',new Date(a.at*1000).toLocaleString(language==='ar'?'ar-SA-u-ca-gregory':'en-GB',{timeZone:'Asia/Riyadh'})),identity);return row;
    }));
    if(!data.audit.length)$('audit-list').append(labelNode('p','noActivity','small'));
    syncMode();renderSettingsStatus();filterUsers();
  }
  function setupSettings(){
    showSettings(location.hash||'');
    window.addEventListener('hashchange',()=>showSettings(location.hash,true));
    document.querySelectorAll('[data-operation-mode]').forEach(button=>button.addEventListener('click',()=>{
      if($('operation-mode').value!==button.dataset.operationMode){$('operation-mode').value=button.dataset.operationMode;$('live-reviewed').checked=false;}syncMode();
    }));
    $('operation-mode').addEventListener('change',syncMode);
    $('staff-search').addEventListener('input',filterUsers);
    $('add-user-toggle').addEventListener('click',()=>setAddUserOpen(!addingUser));
    $('cancel-add-user').addEventListener('click',()=>{$('user-form').reset();setAddUserOpen(false);});
  }
  $('language-toggle').addEventListener('click',()=>{language=language==='ar'?'en':'ar';localStorage.setItem('appointment-ui-language',language);translate();});
  async function init(){translate();state=await api('/api/auth/state');csrf=state.csrf;
    if(document.body.dataset.page==='account'){if(location.pathname==='/login'&&state.user){location.assign(state.user.must_change?'/account':'/');return;}account();$('account-form').addEventListener('submit',e=>{e.preventDefault();action(e.currentTarget,async()=>{if(location.pathname==='/account'){await api('/api/auth/password',{current_password:$('current-password').value,password:$('password').value});location.assign('/login');return;}if(!state.configured)await api('/api/auth/bootstrap',{username:$('username').value,display_name:$('display-name').value,password:$('password').value});const data=await api('/api/auth/login',{username:$('username').value,password:$('password').value});$('password').value='';location.assign(data.user.must_change?'/account':'/');});});}
    else{
      setupSettings();await refreshSettings(true);
      $('operation-form').addEventListener('submit',e=>{e.preventDefault();action(e.currentTarget,async()=>{
        await api('/api/operator/settings',{mode:$('operation-mode').value,phones:$('staff-phones').value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean),reviewed:$('live-reviewed').checked});await refreshSettings(true);notice(t('saved'));
      });});
      $('user-form').addEventListener('submit',e=>{e.preventDefault();action(e.currentTarget,async()=>{
        await api('/api/users',{username:$('new-username').value,display_name:$('new-name').value,role:$('new-role').value,password:$('new-password').value});$('user-form').reset();setAddUserOpen(false);await refreshSettings();notice(t('saved'));
      });});
      $('shutdown-app')?.addEventListener('click',async()=>{if(!confirm(t('closeConfirm')))return;try{await api('/api/operator/shutdown',{});const main=node('main',undefined,'account-main');main.append(node('h1',t('appClosed')),node('p',t('closeTab')));document.body.replaceChildren(main);}catch(e){notice(e.message,true);}});
    }
  }
  init().catch(e=>notice(e.message||t('network'),true));
})();
