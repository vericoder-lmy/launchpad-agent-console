// 画面部分：紫色流光背景、真机照片上的灯光。都是自己写的 WebGL2，思路参考 reactbits 的 Silk / SoftAurora。
function program(gl,frag){
  const p=gl.createProgram();
  for(const[type,src]of[[gl.VERTEX_SHADER,`#version 300 es
out vec2 v;void main(){vec2 p=vec2(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.);v=vec2(p.x,-p.y)*.5+.5;gl_Position=vec4(p,0,1);}`],[gl.FRAGMENT_SHADER,'#version 300 es\nprecision highp float;\n'+frag]]){
    const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);gl.attachShader(p,s);
    if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)&&!gl.isContextLost())throw Error(gl.getShaderInfoLog(s));
  }
  gl.linkProgram(p);gl.useProgram(p);gl.bindVertexArray(gl.createVertexArray());
  return name=>gl.getUniformLocation(p,name);
}
function canvasGL(cv,start){ // 显卡重置或睡眠唤醒后自动重建
  let ready=false;
  const gl=cv.getContext('webgl2',{alpha:false,antialias:false,powerPreference:'low-power'});
  if(!gl)return null;
  cv.addEventListener('webglcontextlost',e=>{e.preventDefault();ready=false});
  cv.addEventListener('webglcontextrestored',()=>{start(gl);ready=true});
  start(gl);ready=true;
  return{gl,get ready(){return ready&&!gl.isContextLost()}};
}

const SILK=`uniform vec2 R,M;uniform float T;out vec4 o;
float h(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float n(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+1.),f.x),f.y);}
float fb(vec2 p){float a=.5,s=0.;for(int i=0;i<3;i++){s+=a*n(p);p=mat2(1.6,1.2,-1.2,1.6)*p;a*=.5;}return s;}
void main(){
  vec2 p=(gl_FragCoord.xy-.5*R)/R.y;float t=T*.07;
  vec2 q=p+(vec2(fb(p*1.3+vec2(t,-t*.7)),fb(p*1.3+vec2(5.2-t*.8,1.3+t)))-.45)*.85;
  vec2 m=M-p;q+=m*.18*exp(-dot(m,m)*5.);
  float fold=pow(.5+.5*sin(q.x*2.6+q.y*4.6+2.6*fb(q*1.5-t*.6)+T*.16),3.);
  float line=0.;
  for(int i=0;i<5;i++){float k=float(i),y=q.y+.42-.21*k+.15*sin(q.x*(1.4+.27*k)+T*(.13+.03*k)+k*1.9);line+=(.0016+.0007*k)/(abs(y)+.0045);}
  vec3 c=vec3(.040,.018,.072)+vec3(.34,.10,.52)*fold*.62+vec3(.80,.50,1.)*line*(.2+.6*fold)*.75;
  c+=vec3(.30,.12,.48)*exp(-dot(m,m)*9.)*.16;
  c*=1.-.35*smoothstep(.35,1.25,length(p));
  o=vec4(c+(h(gl_FragCoord.xy+fract(T))-.5)/140.,1);
}`;
function Background(cv){
  let u,mouse=[0,.2],at=[0,.2];
  const g=canvasGL(cv,gl=>{const f=program(gl,SILK);u={R:f('R'),M:f('M'),T:f('T')}});
  addEventListener('pointermove',e=>mouse=[(e.clientX-innerWidth/2)/innerHeight,.5-e.clientY/innerHeight]);
  return t=>{
    if(!g?.ready)return;
    const gl=g.gl,k=Math.min(1,900/innerWidth),w=Math.round(innerWidth*k),h=Math.round(innerHeight*k); // 低分辨率渲染，省显卡
    if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h}
    at=at.map((a,i)=>a+(mouse[i]-a)*.06);
    gl.viewport(0,0,w,h);gl.uniform2f(u.R,w,h);gl.uniform2f(u.M,...at);gl.uniform1f(u.T,t);gl.drawArrays(gl.TRIANGLES,0,3);
  };
}

const GRID={x:.0990,y:.0969,p:.1001}; // 照片里第一个键的中心和间距（tools/make_photo.py 量出来的）
const GLOW=`uniform sampler2D P,L;in vec2 v;out vec4 o;
vec3 lin(vec3 c){return pow(c,vec3(2.2));}
bool rim(ivec2 c){return c.x==8||c.y==0;}
void main(){
  vec3 ph=lin(texture(P,vec2(v.x,v.y*.5)).rgb);float m=texture(P,vec2(v.x,.5+v.y*.5)).r;
  vec2 g=(v-vec2(${GRID.x},${GRID.y}))/${GRID.p};ivec2 c=ivec2(clamp(round(g),0.,8.));vec2 d=g-vec2(c);
  vec3 me=lin(texelFetch(L,c,0).rgb),near=vec3(0);
  for(int y=-2;y<3;y++)for(int x=-2;x<3;x++){ivec2 k=c+ivec2(x,y);if(k.x<0||k.y<0||k.x>8||k.y>8)continue;
    vec2 e=g-vec2(k);near+=lin(texelFetch(L,k,0).rgb)*exp(-dot(e,e)*2.1)*(rim(k)?.2:1.);}
  float top=max(me.r,max(me.g,me.b)),r=dot(d,d)*4.;
  vec3 body=ph*.55+ph*near*2.2+near*.010;          // 机身：环境光 + 旁边的灯照过来
  vec3 lit=rim(c)?ph*.10+me*min(1.5,1./max(top,.01))                    // 深色键：字和边框发光
    :ph*.055*(1.-.7*top)+me*min(mix(.62,1.5,exp(-r*1.2)),1./max(top,.01))+top*top*.03*exp(-r*4.); // 硅胶键：中间最亮，提亮时不改变色相
  o=vec4(pow(min(mix(body,lit,m),1.),vec3(1./2.2)),1);
}`;
function Device(cv,photo){
  let last;
  const texture=(gl,unit)=>{gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());
    for(const k of['WRAP_S','WRAP_T'])gl.texParameteri(gl.TEXTURE_2D,gl['TEXTURE_'+k],gl.CLAMP_TO_EDGE)};
  const g=canvasGL(cv,gl=>{
    const u=program(gl,GLOW);gl.uniform1i(u('P'),0);gl.uniform1i(u('L'),1);
    texture(gl,0);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,photo);gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
    texture(gl,1);for(const k of['MIN','MAG'])gl.texParameteri(gl.TEXTURE_2D,gl['TEXTURE_'+k+'_FILTER'],gl.NEAREST);
  });
  const draw=px=>{ // px：81 个灯的屏幕颜色，RGBA，左上到右下
    last=px;
    const s=Math.min(photo.width,Math.round(cv.clientWidth*devicePixelRatio))||1;
    if(cv.width!==s)cv.width=cv.height=s;
    if(!g){ // 没有 WebGL2：简单画法
      const c=cv.getContext('2d'),w=photo.width;c.drawImage(photo,0,0,w,w,0,0,s,s);c.fillStyle='#0008';c.fillRect(0,0,s,s);
      for(let i=0;i<81;i++){c.fillStyle=`rgba(${px[i*4]},${px[i*4+1]},${px[i*4+2]},.8)`;
        c.fillRect((GRID.x+i%9*GRID.p-.041)*s,(GRID.y+(i/9|0)*GRID.p-.041)*s,.082*s,.082*s)}
      return;
    }
    if(!g.ready)return;
    const gl=g.gl;gl.viewport(0,0,s,s);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,9,9,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array(px.buffer));
    gl.drawArrays(gl.TRIANGLES,0,3);
  };
  new ResizeObserver(()=>last&&draw(last)).observe(cv);
  cv.addEventListener('webglcontextrestored',()=>last&&draw(last));
  return draw;
}
function Aura(cv){ // 设备周围的环境光，颜色跟着灯走
  const c=cv.getContext('2d'),small=new OffscreenCanvas(9,9),s=small.getContext('2d');
  return px=>{s.putImageData(new ImageData(px,9,9),0,0);c.clearRect(0,0,40,40);c.filter='blur(3px)';c.drawImage(small,9,9,22,22)};
}
