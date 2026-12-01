// A small DOM model exercises the controller against the actual page structure.
class Element {
  constructor(tag='div', owner=null) {
    this.tag=tag;this.owner=owner;this.children=[];this.textContent='';this.dataset={};this.listeners={};this.attributes={};
    this.className='';this.files=[];this.parentElement=null;this._value=undefined;
    this.paused=true;
    this.classList={
      contains:name=>this.className.split(/\s+/).includes(name),
      toggle:(name,force)=>{const set=new Set(this.className.split(/\s+/).filter(Boolean));const on=force??!set.has(name);on?set.add(name):set.delete(name);this.className=[...set].join(' ');return on;},
      add:(name)=>this.classList.toggle(name,true),remove:(name)=>this.classList.toggle(name,false)
    };
  }
  set id(value){this.attributes.id=value;this.owner?.nodes.set(value,this);}
  set innerHTML(value){this.replaceChildren();parseInto(this,value,this.owner);}
  get id(){return this.attributes.id||'';}
  set value(value){this._value=String(value);}
  get value(){return this._value??(this.tag==='select'?this.options[0]?.value||'':'');}
  get options(){return this.children.filter(n=>n.tag==='option');}
  get lastElementChild(){return this.children.at(-1);}
  append(...nodes){for(const node of nodes){node.remove?.();node.parentElement=this;this.children.push(node);}}
  prepend(...nodes){for(const node of [...nodes].reverse()){node.remove?.();node.parentElement=this;this.children.unshift(node);}}
  replaceChildren(...nodes){for(const node of this.children)node.parentElement=null;this.children=[];if(this.tag==='select')this._value=undefined;this.append(...nodes);}
  insertBefore(node,before){node.remove?.();const index=this.children.indexOf(before);node.parentElement=this;this.children.splice(index<0?this.children.length:index,0,node);}
  before(...nodes){for(const node of nodes)this.parentElement?.insertBefore(node,this);}
  after(...nodes){const parent=this.parentElement;if(!parent)return;const next=parent.children[parent.children.indexOf(this)+1];for(const node of nodes)parent.insertBefore(node,next);}
  remove(){if(this.parentElement){const siblings=this.parentElement.children;siblings.splice(siblings.indexOf(this),1);this.parentElement=null;}}
  addEventListener(event,fn){const previous=this.listeners[event];this.listeners[event]=previous?(...args)=>Promise.all([previous(...args),fn(...args)]):fn;}
  dispatchEvent(event){this.listeners[event.type]?.(event);return true;}
  setAttribute(name,value){
    if(name==='id')this.id=value;
    else if(name==='class')this.className=value;
    else if(name.startsWith('data-'))this.dataset[name.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=String(value);
    else this.attributes[name]=String(value);
  }
  getAttribute(name){
    if(name==='class')return this.className;
    if(name==='open')return this.open?'':null;
    if(name.startsWith('data-'))return this.dataset[name.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]??null;
    return this.attributes[name]??null;
  }
  removeAttribute(name){delete this.attributes[name];}
  matches(selector){
    const attributes=[...selector.matchAll(/\[([^=\]]+)(?:=["']?([^"'\]]*)["']?)?\]/g)];
    if(attributes.some(([,key,value])=>value===undefined?this.getAttribute(key)===null:this.getAttribute(key)!==value))return false;
    const base=selector.replace(/\[[^\]]*\]/g,'');
    const id=base.match(/#([\w-]+)/);if(id&&this.id!==id[1])return false;
    const cls=base.match(/\.([\w-]+)/);if(cls&&!this.classList.contains(cls[1]))return false;
    const tag=base.match(/^[\w-]+/);return !tag||this.tag===tag[0];
  }
  querySelectorAll(selector){
    const parts=selector.trim().split(/\s+/),result=[];
    const matchesPath=node=>{if(!node.matches(parts.at(-1)))return false;let parent=node.parentElement;for(let i=parts.length-2;i>=0;i--){while(parent&&!parent.matches(parts[i]))parent=parent.parentElement;if(!parent)return false;parent=parent.parentElement;}return true;};
    const visit=node=>{for(const child of node.children||[]){if(child.matches&&matchesPath(child))result.push(child);visit(child);}};visit(this);return result;
  }
  querySelector(selector){return this.querySelectorAll(selector)[0]||null;}
  closest(selector){for(let node=this;node;node=node.parentElement)if(node.matches(selector))return node;return null;}
  focus(){if(this.owner)this.owner.activeElement=this;}
  blur(){if(this.owner?.activeElement===this)this.owner.activeElement=null;}
  pause(){this.paused=true;}
  reportValidity(){return true;}
  reset(){
    for(const tag of ['input','select','textarea'])for(const element of this.querySelectorAll(tag)){
      element.value=element.attributes.value??(tag==='select'?element.options[0]?.value||'':'');
      element.checked=element.attributes.checked!==undefined;
    }
  }
  get text(){return this.textContent+this.children.map(n=>n.text??n.textContent??'').join(' ');}
}
function parseInto(root,template,document){
  const stack=[root],voidTags=new Set(['meta','link','input','br','hr']);
  for(const token of template.match(/<[^>]+>|[^<]+/g)){
    if(token.startsWith('<!'))continue;
    const end=token.match(/^<\/([\w-]+)/);if(end){if(stack.at(-1).tag===end[1])stack.pop();continue;}
    const tag=token.match(/^<([\w-]+)([^>]*)>/);
    if(tag){
      const node=new Element(tag[1],document);
      for(const [,key,value] of tag[2].matchAll(/([\w-]+)(?:="([^"]*)")?/g)){node.setAttribute(key,value??'');if(['value','type','href','disabled','hidden','checked'].includes(key))node[key]=value??true;}
      if(node.tag==='option'&&node.attributes.selected!==undefined)stack.at(-1).value=node.value;
      stack.at(-1).append(node);if(!voidTags.has(node.tag))stack.push(node);
    }else if(token.trim())stack.at(-1).textContent+=token.trim();
  }
}
export function makeDocument(template){
  const document={nodes:new Map(),activeElement:null,hidden:false};
  const root=new Element('document',document);parseInto(root,template,document);
  document.documentElement=root.querySelector('html');
  document.body=root.querySelector('body');
  document.getElementById=id=>document.nodes.get(id)||null;
  document.createElement=tag=>new Element(tag,document);
  document.createTextNode=text=>({text});
  document.querySelectorAll=selector=>root.querySelectorAll(selector);
  document.querySelector=selector=>root.querySelector(selector);
  return document;
}
