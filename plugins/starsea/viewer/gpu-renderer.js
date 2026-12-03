/* Offline WebGL2 renderer for Starsea. No memory, network or storage access.
 * const gpu = new StarseaGPURenderer(canvas, {onContextLost, onContextRestored});
 * gpu.resize(cssWidth, cssHeight, devicePixelRatio);
 * gpu.render({width, height, dpr, view, time, stars, lines, particles});
 * Stars use CSS coordinates: {x,y,r,color:[r,g,b],alpha,flags:{...}}.
 * Lines: {ax,ay,bx,by,color:[r,g,b,a]}, or packed XYRGBA vertices.
 * Background and all graphical marks are drawn by WebGL; labels belong in DOM.
 */
class StarseaGPURenderer {
  constructor(canvas, options = {}) {
    if (!canvas || typeof canvas.getContext !== 'function') throw new Error('需要可用的星图画布。');
    this.canvas = canvas;
    this.onContextLost = options.onContextLost || null;
    this.onContextRestored = options.onContextRestored || null;
    this.gl = canvas.getContext('webgl2', {
      alpha: false, antialias: true, depth: false, stencil: false,
      premultipliedAlpha: true, preserveDrawingBuffer: !!options.preserveDrawingBuffer,
      powerPreference: 'high-performance', failIfMajorPerformanceCaveat: false
    });
    if (!this.gl) throw new Error('当前浏览器未能初始化 WebGL2，请开启硬件加速或改用列表查看。');
    this.width = 1; this.height = 1; this.dpr = 1;
    this._lost = false; this._destroyed = false;
    this._stats = {frames: 0, drawCalls: 0, lastDrawCalls: 0, backgroundPasses: 0, stars: 0, lineSegments: 0, particles: 0};
    this._lostHandler = event => {
      event.preventDefault(); this._lost = true;
      if (typeof this.onContextLost === 'function') this.onContextLost();
    };
    this._restoredHandler = () => {
      try {
        this._lost = false; this._initialize();
        if (typeof this.onContextRestored === 'function') this.onContextRestored();
      } catch (error) {
        this._lost = true;
        if (typeof this.onContextLost === 'function') this.onContextLost(error);
      }
    };
    canvas.addEventListener('webglcontextlost', this._lostHandler);
    canvas.addEventListener('webglcontextrestored', this._restoredHandler);
    this._initialize();
  }

  _program(vertex, fragment) {
    const gl = this.gl;
    const shaders = [];
    let program = null;
    try {
      for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
        const shader = gl.createShader(type); shaders.push(shader);
        gl.shaderSource(shader, source); gl.compileShader(shader);
        if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error('GPU 着色器编译失败：' + gl.getShaderInfoLog(shader));
      }
      program = gl.createProgram();
      shaders.forEach(s => gl.attachShader(program, s)); gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error('GPU 渲染程序链接失败：' + gl.getProgramInfoLog(program));
      return program;
    } catch (error) {
      if (program) gl.deleteProgram(program);
      throw error;
    } finally { shaders.forEach(s => gl.deleteShader(s)); }
  }

  _initialize() {
    const gl = this.gl;
    this._programs = [];
    this._backgroundKey = null;
    this._backgroundTexture = null; this._backgroundFbo = null;
    const fullVertex = `#version 300 es
      precision highp float;
      out vec2 vUv;
      void main(){
        vec2 p=vec2((gl_VertexID==1)?3.0:-1.0,(gl_VertexID==2)?3.0:-1.0);
        vUv=(p+1.0)*0.5; gl_Position=vec4(p,0.0,1.0);
      }`;
    const skyFragment = `#version 300 es
      precision highp float;
      in vec2 vUv;
      uniform vec2 uResolution;
      uniform float uQuiet;
      out vec4 outColor;
      float hash(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
      float noise(vec2 p){
        vec2 i=floor(p),f=fract(p);f=f*f*(3.0-2.0*f);
        return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+1.0),f.x),f.y);
      }
      float cloud(vec2 p){return noise(p)*0.56+noise(p*2.03+17.1)*0.29+noise(p*4.09+9.4)*0.15;}
      void main(){
        vec2 uv=vec2(vUv.x,1.0-vUv.y);
        vec2 p=(uv-0.5)*vec2(uResolution.x/max(uResolution.y,1.0),1.0);
        float edgeQuiet=smoothstep(0.09,0.74,length(p*vec2(0.9,1.1)));
        float n=cloud(p*3.2+vec2(6.2,1.4));
        float wisps=cloud(p*5.0+vec2(15.3,9.1));
        float band=exp(-pow((p.y+p.x*0.31+0.19+(n-0.5)*0.18)/0.17,2.0));
        float nebula=pow(max(0.0,n-0.28),1.65)*(0.34+0.66*edgeQuiet);
        vec3 base=vec3(0.023,0.039,0.073);
        vec3 color=base+vec3(0.065,0.082,0.190)*nebula*uQuiet;
        color+=vec3(0.100,0.048,0.180)*band*wisps*edgeQuiet*uQuiet;
        // Small distant stars are deliberately much dimmer than memory marks.
        vec2 grid=uv*vec2(uResolution.x/29.0,uResolution.y/29.0);
        vec2 cell=floor(grid),local=fract(grid);
        float seed=hash(cell+vec2(3.8,2.4));
        vec2 starCenter=vec2(0.19+0.62*hash(cell+1.7),0.19+0.62*hash(cell+7.9));
        float distancePx=length((local-starCenter)*29.0);
        float star=(1.0-smoothstep(0.20,0.96,distancePx))*step(0.82,seed);
        color+=vec3(0.50,0.62,0.84)*star*(0.12+0.16*hash(cell+25.1))*(0.45+0.55*edgeQuiet)*uQuiet;
        float vignette=1.0-0.18*smoothstep(0.35,1.05,length((uv-0.5)*1.6));
        outColor=vec4(color*vignette,1.0);
      }`;
    this._skyProgram = this._program(fullVertex, skyFragment);
    this._programs.push(this._skyProgram);
    this._skyUniforms = {resolution: gl.getUniformLocation(this._skyProgram, 'uResolution'), quiet: gl.getUniformLocation(this._skyProgram, 'uQuiet')};
    this._copyProgram = this._program(fullVertex, `#version 300 es
      precision highp float;in vec2 vUv;uniform sampler2D uSky;out vec4 outColor;
      void main(){outColor=texture(uSky,vUv);}`);
    this._programs.push(this._copyProgram);
    this._copyUniform = gl.getUniformLocation(this._copyProgram, 'uSky');
    this._fullVao = gl.createVertexArray();

    this._lineProgram = this._program(`#version 300 es
      precision highp float;
      layout(location=0) in vec2 aPosition;layout(location=1) in vec4 aColor;
      uniform vec2 uResolution;out vec4 vColor;
      void main(){vec2 p=aPosition/uResolution;gl_Position=vec4(p.x*2.0-1.0,1.0-p.y*2.0,0,1);vColor=aColor;}`,
      `#version 300 es
      precision highp float;in vec4 vColor;out vec4 outColor;
      void main(){outColor=vec4(vColor.rgb*vColor.a,vColor.a);}`);
    this._programs.push(this._lineProgram);
    this._lineResolution = gl.getUniformLocation(this._lineProgram, 'uResolution');
    this._lineVao = gl.createVertexArray(); this._lineBuffer = gl.createBuffer();
    gl.bindVertexArray(this._lineVao); gl.bindBuffer(gl.ARRAY_BUFFER, this._lineBuffer);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0,2,gl.FLOAT,false,24,0);
    gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1,4,gl.FLOAT,false,24,8);

    this._spriteProgram = this._program(`#version 300 es
      precision highp float;
      layout(location=0) in vec4 aGeometry; // CSS x, y, radius, opacity
      layout(location=1) in vec4 aPaint;    // RGB, packed visual flags
      uniform vec2 uResolution;
      out vec2 vLocal;flat out vec3 vColor;flat out float vRadius;flat out float vAlpha;flat out int vFlags;
      void main(){
        vec2 corner;
        if(gl_VertexID==0)corner=vec2(-1,-1);else if(gl_VertexID==1)corner=vec2(1,-1);
        else if(gl_VertexID==2)corner=vec2(-1,1);else if(gl_VertexID==3)corner=vec2(-1,1);
        else if(gl_VertexID==4)corner=vec2(1,-1);else corner=vec2(1,1);
        float extent=(int(aPaint.w+0.5)&512)!=0?44.0:max(aGeometry.z*4.3,aGeometry.z+14.0);
        vec2 pixel=aGeometry.xy+corner*extent;
        gl_Position=vec4(pixel.x/uResolution.x*2.0-1.0,1.0-pixel.y/uResolution.y*2.0,0,1);
        vLocal=corner*extent;vColor=aPaint.rgb;vRadius=aGeometry.z;vAlpha=aGeometry.w;vFlags=int(aPaint.w+0.5);
      }`, `#version 300 es
      precision highp float;
      in vec2 vLocal;flat in vec3 vColor;flat in float vRadius;flat in float vAlpha;flat in int vFlags;
      uniform float uDpr;out vec4 outColor;
      bool has(int flag){return (vFlags&flag)!=0;}
      float ring(float distance,float radius,float width){
        float aa=max(fwidth(distance)*0.7,0.45/max(uDpr,1.0));
        return 1.0-smoothstep(width*0.5-aa,width*0.5+aa,abs(distance-radius));
      }
      float disc(float distance,float radius){
        float aa=max(fwidth(distance)*0.7,0.45/max(uDpr,1.0));
        return 1.0-smoothstep(radius-aa,radius+aa,distance);
      }
      void over(inout vec4 result,vec3 color,float alpha){
        alpha=clamp(alpha,0.0,1.0);result.rgb=color*alpha+result.rgb*(1.0-alpha);result.a=alpha+result.a*(1.0-alpha);
      }
      void main(){
        float d=length(vLocal),r=max(vRadius,0.6),opacity=clamp(vAlpha,0.0,1.0);
        if(opacity<=0.001)discard;
        bool particle=has(256),selected=has(16),matched=has(32),hovered=has(64);
        float emphasis=selected?1.68:(hovered?1.43:(matched?1.40:1.0));
        vec3 haloColor=mix(vColor,vec3(0.54,0.70,1.0),matched?0.36:0.06);
        vec4 result=vec4(0.0);
        if(particle){
          float halo=exp(-d*d/(r*r*3.1))*0.34;
          over(result,vColor,halo*opacity);
          over(result,mix(vColor,vec3(0.93,0.97,1.0),0.65),disc(d,max(0.65,r*0.48))*opacity);
        }else if(has(512)){
          float fade=clamp(d/44.0,0.0,1.0);
          float halo=fade<0.5?mix(0.24,0.08,fade*2.0):mix(0.08,0.0,(fade-0.5)*2.0);
          over(result,vec3(1.0,0.886,0.667),halo*opacity);
          over(result,vec3(1.0,0.973,0.902),disc(d,r)*0.92*opacity);
        }else{
          // Every memory has a halo, even at rest. Selected/search marks remain brighter.
          float halo=exp(-d*d/(r*r*3.5))*0.17+exp(-d*d/(r*r*10.4))*0.025;
          over(result,haloColor,halo*opacity*emphasis);
          over(result,vColor,ring(d,r,selected?1.75:(matched?1.55:1.15))*opacity);
          over(result,mix(vColor,vec3(0.94,0.97,1.0),0.67),disc(d,selected?2.0:1.30)*opacity*0.88);
          if(has(2)){
            float angle=atan(vLocal.y,vLocal.x);
            float dash=step(0.42,fract((angle+3.14159265)/6.28318531*15.0));
            over(result,vec3(0.85,0.74,0.50),ring(d,r+3.2,0.85)*dash*opacity*0.82);
          }
          if(has(1)){
            vec2 q=vLocal-vec2(r*0.80,-r*0.80);
            float diamond=1.0-smoothstep(2.0,2.7,abs(q.x)+abs(q.y));
            over(result,vec3(0.90,0.74,0.47),diamond*opacity);
          }
          if(has(4)){
            vec2 a=vec2(-r*0.72,r*0.72),b=-a,p=vLocal-a;
            float h=clamp(dot(p,b-a)/dot(b-a,b-a),0.0,1.0);
            float distance=length(p-(b-a)*h);
            over(result,vec3(0.73,0.68,0.80),disc(distance,0.6)*opacity);
          }
          if(has(8)){
            float angle=atan(vLocal.y,vLocal.x);
            float dash=step(0.67,fract((angle+3.14159265)/6.28318531*22.0));
            over(result,vec3(0.60,0.59,0.68),ring(d,r+5.2,0.9)*dash*opacity);
          }
          if(has(128))over(result,vec3(0.96,0.44,0.33),disc(length(vLocal-vec2(0.0,r+3.0)),1.1)*opacity);
          if(matched)over(result,vec3(0.71,0.84,1.0),ring(d,r+6.0,0.8)*0.68*opacity);
          if(selected)over(result,vec3(0.86,0.93,1.0),ring(d,r+9.0,1.0)*0.88);
        }
        if(result.a<0.001)discard;
        outColor=result;
      }`);
    this._programs.push(this._spriteProgram);
    this._spriteUniforms={resolution:gl.getUniformLocation(this._spriteProgram,'uResolution'),dpr:gl.getUniformLocation(this._spriteProgram,'uDpr')};
    this._spriteVao=gl.createVertexArray(); this._spriteBuffer=gl.createBuffer();
    gl.bindVertexArray(this._spriteVao); gl.bindBuffer(gl.ARRAY_BUFFER,this._spriteBuffer);
    gl.enableVertexAttribArray(0);gl.vertexAttribPointer(0,4,gl.FLOAT,false,32,0);gl.vertexAttribDivisor(0,1);
    gl.enableVertexAttribArray(1);gl.vertexAttribPointer(1,4,gl.FLOAT,false,32,16);gl.vertexAttribDivisor(1,1);
    gl.bindVertexArray(null);gl.bindBuffer(gl.ARRAY_BUFFER,null);
    gl.disable(gl.DEPTH_TEST);gl.disable(gl.CULL_FACE);gl.disable(gl.STENCIL_TEST);
    gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
    const debug=gl.getExtension('WEBGL_debug_renderer_info');
    this._renderer=debug?String(gl.getParameter(debug.UNMASKED_RENDERER_WEBGL)):String(gl.getParameter(gl.RENDERER));
    this._vendor=debug?String(gl.getParameter(debug.UNMASKED_VENDOR_WEBGL)):String(gl.getParameter(gl.VENDOR));
    this._unmasked=!!debug;
  }

  resize(width,height,dpr=1) {
    this.width=Math.max(1,Number.isFinite(width)?width:1);
    this.height=Math.max(1,Number.isFinite(height)?height:1);
    this.dpr=Math.max(0.5,Math.min(3,Number.isFinite(dpr)?dpr:1));
    const pw=Math.max(1,Math.round(this.width*this.dpr)),ph=Math.max(1,Math.round(this.height*this.dpr));
    if(this.canvas.width!==pw||this.canvas.height!==ph){
      this.canvas.width=pw;this.canvas.height=ph;this._backgroundKey=null;
    }
    if(!this._lost&&!this._destroyed)this.gl.viewport(0,0,pw,ph);
  }

  _background(view) {
    const gl=this.gl,quiet=view==='sphere'?1.0:0.28;
    const key=[this.canvas.width,this.canvas.height,quiet].join(':');
    let draws=1;
    if(key!==this._backgroundKey){
      if(this._backgroundTexture)gl.deleteTexture(this._backgroundTexture);
      if(this._backgroundFbo)gl.deleteFramebuffer(this._backgroundFbo);
      this._backgroundTexture=gl.createTexture();this._backgroundFbo=gl.createFramebuffer();
      const scale=Math.min(1,1536/Math.max(this.canvas.width,this.canvas.height));
      const bw=Math.max(1,Math.round(this.canvas.width*scale)),bh=Math.max(1,Math.round(this.canvas.height*scale));
      gl.bindTexture(gl.TEXTURE_2D,this._backgroundTexture);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,bw,bh,0,gl.RGBA,gl.UNSIGNED_BYTE,null);
      gl.bindFramebuffer(gl.FRAMEBUFFER,this._backgroundFbo);
      gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,this._backgroundTexture,0);
      if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE){gl.bindFramebuffer(gl.FRAMEBUFFER,null);throw new Error('GPU 背景缓存初始化失败。');}
      gl.viewport(0,0,bw,bh);gl.disable(gl.BLEND);gl.bindVertexArray(this._fullVao);gl.useProgram(this._skyProgram);
      gl.uniform2f(this._skyUniforms.resolution,this.width,this.height);gl.uniform1f(this._skyUniforms.quiet,quiet);
      gl.drawArrays(gl.TRIANGLES,0,3);this._stats.backgroundPasses++;draws++;
      gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.viewport(0,0,this.canvas.width,this.canvas.height);
      this._backgroundKey=key;
    }
    gl.disable(gl.BLEND);gl.bindVertexArray(this._fullVao);gl.useProgram(this._copyProgram);
    gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,this._backgroundTexture);gl.uniform1i(this._copyUniform,0);
    gl.drawArrays(gl.TRIANGLES,0,3);return draws;
  }

  _lines(lines) {
    if(!lines||!lines.length)return 0;
    const gl=this.gl;
    let data;
    if(ArrayBuffer.isView(lines)||typeof lines[0]==='number'){
      data=lines instanceof Float32Array?lines:new Float32Array(lines);
      if(data.length%12!==0)throw new Error('GPU 连线数据需要每条线两个 XYRGBA 顶点。');
    }else{
      const values=[];
      for(const l of lines){
        if(!l||![l.ax,l.ay,l.bx,l.by].every(Number.isFinite))continue;
        const c=this._color(l.color,0.12);
        values.push(l.ax,l.ay,...c,l.bx,l.by,...c);
      }
      data=new Float32Array(values);
    }
    if(!data.length)return 0;
    gl.bindVertexArray(this._lineVao);gl.bindBuffer(gl.ARRAY_BUFFER,this._lineBuffer);gl.bufferData(gl.ARRAY_BUFFER,data,gl.STREAM_DRAW);
    gl.useProgram(this._lineProgram);gl.uniform2f(this._lineResolution,this.width,this.height);
    gl.drawArrays(gl.LINES,0,data.length/6);this._stats.lineSegments=data.length/12;return 1;
  }

  _color(value,defaultAlpha=1) {
    const c=Array.isArray(value)||ArrayBuffer.isView(value)?value:[0.55,0.72,0.95];
    const clamp=v=>Math.max(0,Math.min(1,v));
    return [0,1,2].map(i=>clamp(Number.isFinite(c[i])?c[i]:0.7)).concat(clamp(Number.isFinite(c[3])?c[3]:defaultAlpha));
  }

  _sprites(stars,particle=false) {
    if(!stars||!stars.length)return 0;
    const gl=this.gl,values=[];
    for(const star of stars){
      if(!star||!Number.isFinite(star.x)||!Number.isFinite(star.y))continue;
      const c=this._color(star.color),alpha=Math.max(0,Math.min(1,Number.isFinite(star.alpha)?star.alpha:c[3]));
      if(alpha<=0)continue;
      const r=Math.max(0.6,Math.min(100,Number.isFinite(star.r)?star.r:particle?1.5:6));
      const f=star.flags||{};
      const mask=particle?256:(f.pin?1:0)|(f.unverified?2:0)|(f.superseded?4:0)|(f.archived?8:0)|(f.selected?16:0)|(f.matched?32:0)|(f.hover?64:0)|(f.ember?128:0)|(f.center?512:0);
      values.push(star.x,star.y,r,alpha,c[0],c[1],c[2],mask);
    }
    if(!values.length)return 0;
    gl.bindVertexArray(this._spriteVao);gl.bindBuffer(gl.ARRAY_BUFFER,this._spriteBuffer);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(values),gl.STREAM_DRAW);
    gl.useProgram(this._spriteProgram);gl.uniform2f(this._spriteUniforms.resolution,this.width,this.height);gl.uniform1f(this._spriteUniforms.dpr,this.dpr);
    gl.drawArraysInstanced(gl.TRIANGLES,0,6,values.length/8);
    if(particle)this._stats.particles=values.length/8;else this._stats.stars=values.length/8;
    return 1;
  }

  render(options={}) {
    if(this._lost||this._destroyed)return false;
    const width=Number.isFinite(options.width)?options.width:this.width,height=Number.isFinite(options.height)?options.height:this.height;
    const dpr=Number.isFinite(options.dpr)?options.dpr:this.dpr;
    this.resize(width,height,dpr);
    const gl=this.gl;this._stats.stars=0;this._stats.particles=0;this._stats.lineSegments=0;
    let calls=this._background(options.view||'sphere');
    gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
    calls+=this._lines(options.lines||[]);
    calls+=this._sprites(options.stars||[],false);
    calls+=this._sprites(options.particles||[],true);
    gl.bindVertexArray(null);gl.bindBuffer(gl.ARRAY_BUFFER,null);
    this._stats.frames++;this._stats.lastDrawCalls=calls;this._stats.drawCalls+=calls;
    return true;
  }

  diagnostics() {
    return Object.assign({api:'WebGL2',renderer:this._renderer,vendor:this._vendor,
      softwareRenderer:this._unmasked?/swiftshader|llvmpipe|softpipe|software|microsoft basic render|\bwarp\b/i.test(this._renderer):null,
      contextLost:this._lost||this.gl.isContextLost(),destroyed:this._destroyed,
      backingWidth:this.canvas.width,backingHeight:this.canvas.height},this._stats);
  }

  destroy() {
    if(this._destroyed)return;
    this.canvas.removeEventListener('webglcontextlost',this._lostHandler);
    this.canvas.removeEventListener('webglcontextrestored',this._restoredHandler);
    if(!this._lost){
      const gl=this.gl;
      (this._programs||[]).forEach(p=>gl.deleteProgram(p));
      [this._fullVao,this._lineVao,this._spriteVao].forEach(v=>{if(v)gl.deleteVertexArray(v);});
      [this._lineBuffer,this._spriteBuffer].forEach(b=>{if(b)gl.deleteBuffer(b);});
      if(this._backgroundTexture)gl.deleteTexture(this._backgroundTexture);
      if(this._backgroundFbo)gl.deleteFramebuffer(this._backgroundFbo);
    }
    this._destroyed=true;
  }
}
globalThis.StarseaGPURenderer=StarseaGPURenderer;
