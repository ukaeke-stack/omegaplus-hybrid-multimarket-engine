(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaAuthSessionContract=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const TOKEN_PATTERN=/^[A-Za-z0-9._~+\/-]+=*$/;
 const STATES=Object.freeze({ANONYMOUS:"anonymous",AUTHENTICATED:"authenticated",EXPIRED:"expired",REVOKED:"revoked"});
 function safeText(value,max=160){return typeof value==="string"&&value.trim().length>0&&value.length<=max&&!/[\u0000-\u001f\u007f]/.test(value);}
 function createSessionManager(options){
  options=options||{};
  const now=typeof options.now==="function"?options.now:()=>Date.now();
  let state=STATES.ANONYMOUS, session=null, generation=0;
  function snapshot(){
   if(state===STATES.AUTHENTICATED&&session&&now()>=session.expiresAt){session=null;state=STATES.EXPIRED;generation++;}
   return Object.freeze({state,generation,subject:session?.subject||null,roles:Object.freeze(session?[...session.roles]:[]),expiresAt:session?.expiresAt||null,authenticated:state===STATES.AUTHENTICATED});
  }
  function establish(input){
   if(!input||typeof input!=="object"||typeof input.accessToken!=="string"||!TOKEN_PATTERN.test(input.accessToken)||!safeText(input.subject)||!Number.isSafeInteger(input.expiresAt)||input.expiresAt<=now()||!Array.isArray(input.roles)||input.roles.length>32||!input.roles.every(role=>safeText(role,64)))return Object.freeze({ok:false,code:"invalid_session"});
   session={accessToken:input.accessToken,subject:input.subject,roles:[...new Set(input.roles)],expiresAt:input.expiresAt};
   state=STATES.AUTHENTICATED;generation++;
   return Object.freeze({ok:true,session:snapshot()});
  }
  function accessToken(){
   snapshot();
   return state===STATES.AUTHENTICATED?session.accessToken:null;
  }
  function authorize(requiredRole){
   const current=snapshot();
   if(!current.authenticated)return false;
   if(requiredRole===undefined||requiredRole===null)return true;
   return safeText(requiredRole,64)&&session.roles.includes(requiredRole);
  }
  function logout(){session=null;state=STATES.ANONYMOUS;generation++;return snapshot();}
  function revoke(){session=null;state=STATES.REVOKED;generation++;return snapshot();}
  return Object.freeze({snapshot,establish,accessToken,authorize,logout,revoke});
 }
 return Object.freeze({STATES,createSessionManager});
});
