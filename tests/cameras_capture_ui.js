/* Run with node tests/cameras_capture_ui.js. */
async function run(source) {
  const assert=(value,message)=>{if(!value)throw Error(message);};
  const html=fs.readFileSync('app/cameras/web/index.html','utf8');
  const elements=new Map(),requests=[];
  const element=id=>{
    if(!elements.has(id)) {
      const select=html.match(new RegExp('<select id="'+id+'">(.*?)</select>','s'));
      const optionItems=select?[...select[1].matchAll(/<option value="([^"]+)"([^>]*)>/g)].map(match=>({
        value:match[1],dataset:{maxFps:match[2].match(/data-max-fps="(\d+)"/)?.[1]}})):[];
      const options=Object.assign({length:optionItems.length,[Symbol.iterator]:Array.prototype[Symbol.iterator]},optionItems);
      elements.set(id,{value:id==='anomaly-multiplier'?'1.25':'',listeners:{},options,
        get selectedOptions(){return optionItems.filter(option=>option.value===this.value);},
        addEventListener(type,callback){this.listeners[type]=callback;}});
    }
    return elements.get(id);
  };
  const optionsFor=id=>[...element(id).options];
  const change=(id,value)=>{element(id).value=value;element(id).listeners.change();};
  const document={hidden:false,activeElement:null,getElementById:element,addEventListener(){}};
  let capabilities=null;
  let actualExposureUs;
  let actualGain;
  let nodeHealth;
  let analysisBitrateBps;
  let settings={capture_mode:'video',snapshot_interval_ms:200,shutter_us:0,width:1280,height:720,fps:15};
  const fetch=(url,options)=>{
    if(url!=='api/capture')return new Promise(()=>{});
    if(options){requests.push(JSON.parse(options.body));settings={...settings,...requests.at(-1)};
      return Promise.resolve({ok:true,json:async()=>({settings})});}
    return Promise.resolve({ok:true,json:async()=>({available:true,settings,capabilities,actual_exposure_us:actualExposureUs,actual_gain:actualGain,node_health:nodeHealth,
      analysis_bitrate_bps:analysisBitrateBps})});
  };
  const api=new Function('document','fetch','Image','setInterval','setTimeout','performance','window',source+'\nreturn {refreshCapture};')(
    document,fetch,class{},()=>{},()=>{},{now:()=>0},{});
  await new Promise(resolve=>setImmediate(resolve));
  assert(!element('capture-panel').hidden,'Native Pi capture controls should be visible');
  assert(!element('capture-main-path').hidden&&element('capture-main-path').textContent==='Main stream'
    &&element('capture-analysis-row').hidden,'Local capture labels its only stream without a Zero path');
  assert(!element('capture-mode-row').hidden,'A source with video and snapshots shows the mode row');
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
  assert(optionsFor('capture-fps').every(x=>Number(x.value)<=15),'Only offer rates supported by full sensor readout');
  await element('capture-apply').onclick();
  sent=requests.at(-1);
  assert(sent.width===3840&&sent.height===2160&&sent.fps===15,'Send clamped FPS with full resolution');
  change('capture-mode','snapshots');change('capture-resolution','1280x720');
  await element('capture-apply').onclick();
  sent=requests.at(-1);
  assert(sent.width===1280&&sent.height===720&&sent.capture_mode==='snapshots','Apply another snapshot resolution after switching modes');
  const shutters=optionsFor('capture-exposure').map(option=>Number(option.value));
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
  assert(optionsFor('capture-mode').find(x=>x.value==='snapshots').disabled,'Remote camera cannot select snapshots');
  for(const value of ['2560x1440','3840x2160']) {
    const option=optionsFor('capture-resolution').find(x=>x.value===value);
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
  assert(element('capture-sensor-row').hidden&&element('capture-bitrate-label').hidden&&element('capture-analysis-row').hidden,
    'Older nodes hide exposure, bitrate and analysis stream in video mode');
  assert(element('capture-main-summary').hidden,'Older agents keep the single video summary');
  assert(element('capture-analysis-resolution-label').hidden&&element('capture-analysis-quality-label').hidden,
    'Keep new analysis controls hidden for older agents');
  capabilities={capture_modes:['video'],resolutions:['640x360','1280x720','1920x1080'],fps:[5,10,15],rotations:[0,180],
    shutters:[0,200,500,1000,2000,4000,8000],bitrates:[2000000,4000000,6000000,8000000],analysis_fps:[0,1,2,3,4,5],
    analysis_resolutions:['main','640x360','1280x720','1920x1080'],analysis_qualities:[50,60,75,85],
    analysis_path:'/analysis',live_exposure:true,note:'Zero'};
  settings={...settings,width:1920,height:1080,fps:15,bitrate:2000000,analysis_fps:0,shutter_us:0,
    analysis_resolution:'main',analysis_quality:75};
  actualExposureUs=7648;
  await api.refreshCapture();
  assert(!element('capture-sensor-row').hidden&&element('capture-sensor-summary').textContent==='Auto exposure (7.65 ms) · Rotation 180°',
    'Show live Auto exposure and rotation as shared sensor settings');
  assert(element('capture-exposure').value==='0','Keep the Auto setting while showing the measurement');
  assert(!element('capture-main-path').hidden&&!element('capture-analysis-row').hidden&&element('capture-analysis-path').textContent==='/analysis',
    'Show the controls for each published path');
  assert(element('capture-main-path').textContent==='/cam','Name the main stream by its path');
  assert(element('capture-mode-row').hidden,'A video-only node hides the mode row');
  assert(element('capture-analysis-summary').textContent==='Off · preview and detection use /cam',
    'Explain the source when the analysis stream is off');
  assert(element('capture-analysis-resolution').disabled&&element('capture-analysis-quality').disabled,
    'Enable resolution and quality only when the analysis stream is on');
  capabilities.gains=[0,1,2];capabilities.awb_modes=['auto'];
  settings={...settings,gain:0,awb:'auto'};actualGain=5.82;
  await api.refreshCapture();
  assert(element('capture-sensor-summary').textContent.includes('Auto gain (× 5.8)'),'Show the live Auto gain');
  actualGain=null;
  await api.refreshCapture();
  assert(!element('capture-sensor-summary').textContent.includes('× 5.8'),'Discard the previous gain when it is unavailable');
  delete capabilities.gains;delete capabilities.awb_modes;delete settings.gain;delete settings.awb;
  nodeHealth={cpu_percent:41.6,memory_used_mb:180,memory_total_mb:416,temperature_c:52};
  await api.refreshCapture();
  assert(element('capture-node-health').textContent==='Camera node: CPU 42% · Memory 180 / 416 MB · Chip 52.0 °C','Show node health');
  nodeHealth=undefined;
  await api.refreshCapture();
  assert(element('capture-node-health').hidden,'Hide node health when unavailable');
  actualExposureUs=null;
  await api.refreshCapture();
  assert(!element('capture-sensor-summary').textContent.includes('7.65 ms'),'Discard the previous reading when exposure is unavailable');
  assert(!element('capture-exposure-label').hidden,'Zero video offers fixed exposure');
  assert(!element('capture-bitrate-label').hidden&&!element('capture-analysis-row').hidden,'Zero offers bitrate and analysis stream');
  for(const value of ['10000','20000','40000']) {
    const option=optionsFor('capture-exposure').find(x=>x.value===value);
    assert(option.hidden&&option.disabled,'Hide exposures the node does not advertise');
  }
  change('capture-exposure','40000');
  assert(element('capture-exposure').value==='0','Fall back to Auto when the selected exposure is unavailable');
  change('capture-exposure','1000');change('capture-bitrate','6000000');change('capture-analysis-fps','4');
  assert(!element('capture-analysis-resolution').disabled&&!element('capture-analysis-quality').disabled,
    'Enable independent analysis controls with an active draft stream');
  change('capture-analysis-resolution','640x360');change('capture-analysis-quality','60');
  await element('capture-apply').onclick();
  sent=requests.at(-1);
  assert(sent.shutter_us===1000&&sent.bitrate===6000000&&sent.analysis_fps===4&&sent.fps===15,
    'Send fixed video exposure, bitrate and analysis stream rate');
  assert(sent.analysis_resolution==='640x360'&&sent.analysis_quality===60,
    'Send independent analysis resolution and JPEG quality');
  analysisBitrateBps=270000;
  await api.refreshCapture();
  assert(element('preview-rate').textContent.includes('4 FPS · CAMERA MJPEG'),'Preview label names the camera MJPEG stream');
  assert(element('capture-sensor-summary').textContent.includes('1 ms requested exposure'),'Keep the requested exposure in the sensor summary');
  assert(element('capture-main-summary').textContent==='H.264 · 1920 × 1080 · 15 FPS · 6 Mbit/s',
    'Show codec, dimensions, frame rate and configured bitrate on the main stream line');
  assert(element('capture-analysis-summary').textContent==='MJPEG · 640 × 360 · 4 FPS · JPEG quality 60 · 0.27 Mbit/s measured',
    'Show independent analysis dimensions, quality and measured bitrate on the analysis stream line');
  analysisBitrateBps=null;
  await api.refreshCapture();
  assert(!element('capture-analysis-summary').textContent.includes('Mbit/s measured'),
    'Clear the bitrate when recent analysis frames are unavailable');
  change('capture-fps','5');change('capture-exposure','8000');
  assert(optionsFor('capture-exposure').find(x=>x.value==='8000').disabled===false,'8 ms fits a 5 FPS frame');
  change('capture-analysis-fps','5');
  await element('capture-apply').onclick();
  assert(requests.at(-1).analysis_fps===5&&requests.at(-1).fps===5,'Analysis rate may equal the video rate');
  assert(element('capture-gain-label').hidden&&element('capture-awb-label').hidden&&!('gain' in requests.at(-1))&&!('awb' in requests.at(-1)),
    'Nodes without gain and white-balance capabilities neither show nor receive them');
  capabilities={...capabilities,gains:[0,1,1.5,2,3,4,6,8,12,16],awb_modes:['auto','incandescent','tungsten','fluorescent','indoor','daylight','cloudy']};
  settings={...settings,gain:0,awb:'auto'};
  await api.refreshCapture();
  assert(!element('capture-gain-label').hidden&&!element('capture-awb-label').hidden,'Zero offers fixed gain and white balance');
  assert(element('capture-sensor-summary').textContent.includes('Auto gain · Auto white balance'),'Summarize automatic gain and white balance');
  change('capture-gain','1.5');change('capture-awb','daylight');
  await element('capture-apply').onclick();
  assert(requests.at(-1).gain===1.5&&requests.at(-1).awb==='daylight','Send fixed gain and white balance');
  await api.refreshCapture();
  assert(element('capture-gain').value==='1.5'&&element('capture-awb').value==='daylight','Show the applied gain and white balance');
  assert(element('capture-sensor-summary').textContent.includes('Gain × 1.5 · White balance daylight'),'Summarize fixed gain and white balance');
  console.log('Local and remote capture resolution, supported modes, FPS, rotation, exposure, gain, white balance, bitrate, analysis stream and apply UI passed.');
}
const fs=require('node:fs');
run(fs.readFileSync('app/cameras/web/app.js','utf8')).catch(error=>{console.error(error);process.exitCode=1;});
