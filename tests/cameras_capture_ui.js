/* Run with node tests/cameras_capture_ui.js. */
async function run(source) {
  const assert=(value,message)=>{if(!value)throw Error(message);};
  const html=fs.readFileSync('app/cameras/web/index.html','utf8');
  const elements=new Map(),requests=[];
  const element=id=>{
    if(!elements.has(id)) {
      const select=html.match(new RegExp('<select id="'+id+'">(.*?)</select>','s'));
      const options=select?[...select[1].matchAll(/<option value="([^"]+)"([^>]*)>/g)].map(match=>({
        value:match[1],dataset:{maxFps:match[2].match(/data-max-fps="(\d+)"/)?.[1]}})):[];
      elements.set(id,{value:id==='anomaly-multiplier'?'1.25':'',listeners:{},options,
        addEventListener(type,callback){this.listeners[type]=callback;}});
    }
    return elements.get(id);
  };
  const change=(id,value)=>{element(id).value=value;element(id).listeners.change();};
  const document={hidden:false,activeElement:null,getElementById:element,addEventListener(){}};
  let capabilities=null;
  let settings={capture_mode:'video',snapshot_interval_ms:200,shutter_us:0,width:1280,height:720,fps:15};
  const fetch=(url,options)=>{
    if(url!=='api/capture')return new Promise(()=>{});
    if(options){requests.push(JSON.parse(options.body));settings={...settings,...requests.at(-1)};
      return Promise.resolve({ok:true,json:async()=>({settings})});}
    return Promise.resolve({ok:true,json:async()=>({available:true,settings,capabilities})});
  };
  const api=new Function('document','fetch','Image','setInterval','setTimeout','performance','window',source+'\nreturn {refreshCapture};')(
    document,fetch,class{},()=>{},()=>{},{now:()=>0},{});
  await new Promise(resolve=>setImmediate(resolve));
  assert(!element('capture-panel').hidden,'Native Pi capture controls should be visible');
  assert(element('capture-mode').value==='video','Initialize current mode');
  assert(!element('capture-resolution-label').hidden&&!element('capture-fps-label').hidden,'Video shows resolution and FPS');
  assert(element('capture-interval-label').hidden&&element('capture-exposure-label').hidden,'Video hides snapshot controls');
  assert(element('capture-resolution').value==='1280x720'&&element('capture-fps').value==='15','Initialize video settings');
  change('capture-mode','snapshots');
  assert(!element('capture-interval-label').hidden&&!element('capture-exposure-label').hidden,'Snapshots show interval and exposure');
  assert(!element('capture-resolution-label').hidden&&element('capture-fps-label').hidden,'Snapshots show resolution and hide video FPS');
  change('capture-resolution','1920x1080');
  change('capture-exposure','40000');
  await element('capture-apply').onclick();
  assert(requests[0].capture_mode==='snapshots'&&requests[0].snapshot_interval_ms===200,'Send snapshot mode and interval');
  assert(requests[0].shutter_us===40000&&requests[0].width===1920&&requests[0].height===1080,'Send snapshot exposure and resolution');
  assert(!('fps' in requests[0]),'Snapshot rate is determined by the interval');
  assert(element('capture-status').textContent.includes('Detection is paused'),'Explain paused detection');
  for(const shutter of ['500','200']) {
    change('capture-exposure',shutter);
    await element('capture-apply').onclick();
    assert(requests.at(-1).shutter_us===Number(shutter),'Send short exposure in microseconds');
  }
  change('capture-mode','video');change('capture-resolution','2560x1440');change('capture-fps','15');
  await element('capture-apply').onclick();
  let sent=requests.at(-1);
  assert(sent.width===2560&&sent.height===1440&&sent.fps===15,'Send selected video resolution and FPS');
  assert(sent.shutter_us===0,'Video uses Auto exposure');
  change('capture-resolution','3840x2160');
  assert(element('capture-fps').value==='15','Clamp full resolution to 15 FPS');
  assert(element('capture-fps').options.every(x=>Number(x.value)<=15),'Only offer rates supported by full sensor readout');
  await element('capture-apply').onclick();
  sent=requests.at(-1);
  assert(sent.width===3840&&sent.height===2160&&sent.fps===15,'Send clamped FPS with full resolution');
  change('capture-mode','snapshots');change('capture-resolution','1280x720');
  await element('capture-apply').onclick();
  sent=requests.at(-1);
  assert(sent.width===1280&&sent.height===720&&sent.capture_mode==='snapshots','Apply another snapshot resolution after switching modes');
  const shutters=element('capture-exposure').options.map(option=>Number(option.value));
  assert(shutters.includes(200)&&shutters.includes(500),'Offer 1/5000 and 1/2000 s');
  assert(shutters.includes(40000)&&shutters.every(value=>value<=40000),'Manual exposure is limited to 1/25 s');
  assert(!element('capture-rotation-label').hidden,'Local Pi camera offers rotation');
  assert(requests.at(-1).rotation===0,'Send current rotation with local settings');
  change('capture-rotation','180');
  await element('capture-apply').onclick();
  assert(requests.at(-1).rotation===180,'Send selected 180-degree rotation');
  capabilities={capture_modes:['video'],resolutions:['640x360','1280x720','1920x1080'],fps:[5,10,15],rotations:[0,180],note:'Remote video controls'};
  settings={...settings,capture_mode:'video',width:1280,height:720,fps:10,shutter_us:0};
  await api.refreshCapture();
  assert(element('capture-mode').options.find(x=>x.value==='snapshots').disabled,'Remote camera cannot select snapshots');
  for(const value of ['2560x1440','3840x2160']) {
    const option=element('capture-resolution').options.find(x=>x.value===value);
    assert(option.disabled&&option.hidden,'Hide resolutions unsupported by the remote source');
  }
  assert(element('capture-note').textContent==='Remote video controls','Explain remote capture capabilities');
  change('capture-resolution','1920x1080');
  await element('capture-apply').onclick();
  assert(requests.at(-1).width===1920&&requests.at(-1).fps===10,'Apply remote camera resolution with its current FPS');
  assert(!element('capture-rotation-label').hidden,'Remote agent advertising rotations offers rotation');
  assert(requests.at(-1).rotation===180,'Keep the applied rotation when changing resolution');
  capabilities={capture_modes:['video'],resolutions:['640x360','1280x720','1920x1080'],fps:[5,10,15],note:'Older node'};
  await api.refreshCapture();
  assert(element('capture-rotation-label').hidden,'Hide rotation for agents without it');
  change('capture-resolution','1280x720');
  await element('capture-apply').onclick();
  assert(!('rotation' in requests.at(-1)),'Do not send rotation to agents without it');
  assert(!('bitrate' in requests.at(-1))&&!('analysis_fps' in requests.at(-1))&&requests.at(-1).shutter_us===0,
    'Older nodes receive neither bitrate, analysis stream nor video exposure');
  assert(element('capture-exposure-label').hidden&&element('capture-bitrate-label').hidden&&element('capture-analysis-label').hidden,
    'Older nodes hide exposure, bitrate and analysis stream in video mode');
  capabilities={capture_modes:['video'],resolutions:['640x360','1280x720','1920x1080'],fps:[5,10,15],rotations:[0,180],
    shutters:[0,200,500,1000,2000,4000,8000],bitrates:[2000000,4000000,6000000,8000000],analysis_fps:[0,1,2,3,4,5],
    analysis_path:'/analysis',note:'Zero'};
  settings={...settings,width:1920,height:1080,fps:15,bitrate:2000000,analysis_fps:0,shutter_us:0};
  await api.refreshCapture();
  assert(!element('capture-exposure-label').hidden,'Zero video offers fixed exposure');
  assert(!element('capture-bitrate-label').hidden&&!element('capture-analysis-label').hidden,'Zero offers bitrate and analysis stream');
  for(const value of ['10000','20000','40000']) {
    const option=element('capture-exposure').options.find(x=>x.value===value);
    assert(option.hidden&&option.disabled,'Hide exposures the node does not advertise');
  }
  change('capture-exposure','1000');change('capture-bitrate','6000000');change('capture-analysis-fps','4');
  await element('capture-apply').onclick();
  sent=requests.at(-1);
  assert(sent.shutter_us===1000&&sent.bitrate===6000000&&sent.analysis_fps===4&&sent.fps===15,
    'Send fixed video exposure, bitrate and analysis stream rate');
  await api.refreshCapture();
  assert(element('preview-rate').textContent.includes('4 FPS · CAMERA MJPEG'),'Preview label names the camera MJPEG stream');
  assert(element('capture-status').textContent.includes('1 ms requested exposure')
    &&element('capture-status').textContent.includes('6 Mbit/s')
    &&element('capture-status').textContent.includes('analysis stream 4 FPS'),'Status summarizes exposure, bitrate and analysis stream');
  change('capture-fps','5');change('capture-exposure','8000');
  assert(element('capture-exposure').options.find(x=>x.value==='8000').disabled===false,'8 ms fits a 5 FPS frame');
  change('capture-analysis-fps','5');
  await element('capture-apply').onclick();
  assert(requests.at(-1).analysis_fps===5&&requests.at(-1).fps===5,'Analysis rate may equal the video rate');
  console.log('Local and remote capture resolution, supported modes, FPS, rotation, exposure, bitrate, analysis stream and apply UI passed.');
}
const fs=require('node:fs');
run(fs.readFileSync('app/cameras/web/app.js','utf8')).catch(error=>{console.error(error);process.exitCode=1;});
