const { app, BrowserWindow, dialog, session } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const { spawn } = require('node:child_process');
let backend, window;
function startBackend(){
  const root=path.join(__dirname,'..');
  const entry=path.join(root,'backend','app.py');
  backend=spawn(process.env.PYTHON||'python3',['-m','uvicorn','app:app','--host','127.0.0.1','--port','8000'],{cwd:path.dirname(entry),stdio:'ignore'});
}
async function makeWindow(){
  window=new BrowserWindow({width:1280,height:900,minWidth:760,minHeight:640,title:'Universal AI Chat to PDF',webPreferences:{contextIsolation:true,nodeIntegration:false,sandbox:true}});
  const local=path.join(__dirname,'..','dist','index.html');
  await window.loadURL(fs.existsSync(local)?`file://${local}`:'http://localhost:5173');
  session.defaultSession.on('will-download',async(_event,item)=>{
    const {filePath}=await dialog.showSaveDialog(window,{defaultPath:item.getFilename(),filters:[{name:'PDF document',extensions:['pdf']}]});
    if(filePath)item.setSavePath(filePath);else item.cancel();
  });
}
app.whenReady().then(()=>{startBackend();makeWindow();});
app.on('window-all-closed',()=>{if(backend)backend.kill();if(process.platform!=='darwin')app.quit();});
app.on('before-quit',()=>{if(backend)backend.kill();});
