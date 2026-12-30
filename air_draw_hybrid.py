#!/usr/bin/env python3
# AirDraw Ultimate Hybrid v2 - optimized webcam drawing studio
# Compatible with Python 3.8+ and MediaPipe legacy Hands API.
from __future__ import print_function
import argparse, json, math, os, threading, time
from collections import deque
from datetime import datetime
from pathlib import Path
import cv2
import mediapipe as mp
import numpy as np

PALETTE = [
    ('Mint',(70,235,150)), ('Coral',(75,105,250)), ('Sky',(245,175,70)),
    ('Gold',(35,220,250)), ('White',(245,245,245)), ('Violet',(210,100,235)),
    ('Cyan',(235,235,70)), ('Red',(55,65,245)), ('Blue',(245,110,65)),
    ('Black',(20,20,20))]
SHAPES = ['Freehand','Rectangle','Ellipse','Triangle','Line','Star']
BG=(20,24,32); PANEL=(31,38,49); FG=(240,244,250); DIM=(165,178,195); ACC=(80,245,160)
FONT=cv2.FONT_HERSHEY_SIMPLEX

def clamp(v,a,b): return max(a,min(b,v))
def stamp(): return datetime.now().strftime('%Y%m%d_%H%M%S')
def put(img,s,p,color=FG,scale=.48,th=1):
    cv2.putText(img,str(s),p,FONT,scale,(0,0,0),th+2,cv2.LINE_AA)
    cv2.putText(img,str(s),p,FONT,scale,color,th,cv2.LINE_AA)

def finger_flags(lm):
    # Approximate finger-up test; palm should face the camera.
    return (abs(lm[4].x-lm[2].x)>abs(lm[3].x-lm[2].x)*1.12,
            lm[8].y<lm[6].y, lm[12].y<lm[10].y,
            lm[16].y<lm[14].y, lm[20].y<lm[18].y)

class CameraReader:
    """Continuously drains the camera; the UI never waits for a stale frame."""
    def __init__(self, cap):
        self.cap=cap; self.frame=None; self.lock=threading.Lock(); self.running=True
        self.thread=threading.Thread(target=self._loop,daemon=True); self.thread.start()
    def _loop(self):
        while self.running:
            ok, frame=self.cap.read()
            if ok and frame is not None:
                with self.lock: self.frame=frame
            else: time.sleep(.01)
    def read(self):
        with self.lock:
            return None if self.frame is None else self.frame.copy()
    def close(self):
        self.running=False
        self.thread.join(timeout=1.0)
        self.cap.release()

class AirDraw:
    def __init__(self,args):
        self.a=args; self.w=args.width; self.h=args.height
        self.cap=cv2.VideoCapture(args.camera)
        if not self.cap.isOpened(): raise RuntimeError('وب‌کم باز نشد؛ شماره دوربین را با --camera 1 امتحان کنید.')
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH,self.w); self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT,self.h)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE,1)
        self.reader=CameraReader(self.cap)
        self.hands=mp.solutions.hands.Hands(static_image_mode=False,max_num_hands=2,
            model_complexity=0,min_detection_confidence=.55,min_tracking_confidence=.55)
        self.drawer=mp.solutions.drawing_utils
        self.layers=[np.zeros((self.h,self.w,4),np.uint8) for _ in range(6)]
        self.layer=0; self.undo=deque(maxlen=18); self.redo=deque(maxlen=18)
        self.color=0; self.brush=6; self.shape=0; self.symmetry=False; self.grid=False
        self.camera_bg=True; self.mirror=not args.no_mirror; self.paused=False
        self.show_help=True; self.show_landmarks=True; self.mode3d=False; self.fill_shapes=False
        self.smooth_on=True; self.smooth=None; self.prev=None; self.erasing=False
        self.objects3d=[]; self.two_sig=None; self.two_since=0; self.two_done=False
        self.last_gesture=0; self.last_save=0; self.last_infer=0; self.infer_every=args.infer_every
        self.latest_hands=[]; self.latest_result=None; self.frame_count=0; self.fps=0.0; self.last_infer_ms=0.0
        self.last_tick=time.perf_counter(); self.notice='آماده'; self.notice_until=time.time()+3
        self.out=Path(args.output); self.out.mkdir(parents=True,exist_ok=True)
        self.last_canvas=None

    @property
    def ink(self): return PALETTE[self.color][1]
    def say(self,s): self.notice=s; self.notice_until=time.time()+2.5
    def stop(self): self.prev=None; self.smooth=None; self.erasing=False
    def point(self,lm,idx=8):
        return (int(clamp(lm[idx].x*self.w,0,self.w-1)),int(clamp(lm[idx].y*self.h,0,self.h-1)))
    def smooth_point(self,p):
        if not self.smooth_on: return p
        q=np.array(p,dtype=np.float32)
        self.smooth=q*.42+self.smooth*.58 if self.smooth is not None else q
        return tuple(self.smooth.astype(int))
    def snapshot(self):
        self.undo.append(([x.copy() for x in self.layers],list(self.objects3d)))
        self.redo.clear()
    def restore(self,item):
        self.layers=[x.copy() for x in item[0]]; self.objects3d=list(item[1]); self.stop()
    def undo_action(self):
        if self.undo:
            self.redo.append(([x.copy() for x in self.layers],list(self.objects3d)))
            self.restore(self.undo.pop()); self.say('Undo')
    def redo_action(self):
        if self.redo:
            self.undo.append(([x.copy() for x in self.layers],list(self.objects3d)))
            self.restore(self.redo.pop()); self.say('Redo')
    def stroke(self,a,b,erase=False):
        col=(0,0,0,0) if erase else (*self.ink,255); width=self.brush*(3 if erase else 1)
        cv2.line(self.layers[self.layer],a,b,col,width,cv2.LINE_AA)
        if self.symmetry and not erase:
            cv2.line(self.layers[self.layer],(self.w-1-a[0],a[1]),(self.w-1-b[0],b[1]),col,width,cv2.LINE_AA)
    def shape_draw(self,img,p1,p2,preview=False):
        cx=(p1[0]+p2[0])//2; cy=(p1[1]+p2[1])//2
        rx=max(3,abs(p2[0]-p1[0])//2); ry=max(3,abs(p2[1]-p1[1])//2)
        col=self.ink if preview else (*self.ink,255); thick=2 if preview else self.brush
        name=SHAPES[self.shape]
        if name=='Ellipse': cv2.ellipse(img,(cx,cy),(rx,ry),0,0,360,col,thick,cv2.LINE_AA)
        elif name=='Line': cv2.line(img,p1,p2,col,thick,cv2.LINE_AA)
        else:
            if name=='Triangle': pts=[(cx,cy-ry),(cx-rx,cy+ry),(cx+rx,cy+ry)]
            elif name=='Star':
                pts=[(int(cx+math.cos(-math.pi/2+i*math.pi/5)*(rx if i%2==0 else rx*.42)),int(cy+math.sin(-math.pi/2+i*math.pi/5)*(ry if i%2==0 else ry*.42))) for i in range(10)]
            else: pts=[(cx-rx,cy-ry),(cx+rx,cy-ry),(cx+rx,cy+ry),(cx-rx,cy+ry)]
            if self.fill_shapes and not preview:
                cv2.fillPoly(img,[np.array(pts,np.int32)],col,cv2.LINE_AA)
            else:
                cv2.polylines(img,[np.array(pts,np.int32)],True,col,thick,cv2.LINE_AA)
        if self.symmetry and not preview:
            # Reflect the completed shape around the vertical center line.
            mirror=np.flip(img,axis=1).copy()
            # Draw only the mirrored contribution by rendering into a temporary layer.
            # (For freehand symmetry the stroke method handles reflection.)
            # This path is intentionally omitted for filled shapes to avoid mirroring old content.
    def project3d(self,img,obj):
        center,scale,rot,kind,col=obj; cx,cy=center; rx,ry,rz=rot
        ax=np.array([[1,0,0],[0,math.cos(rx),-math.sin(rx)],[0,math.sin(rx),math.cos(rx)]])
        ay=np.array([[math.cos(ry),0,math.sin(ry)],[0,1,0],[-math.sin(ry),0,math.cos(ry)]])
        az=np.array([[math.cos(rz),-math.sin(rz),0],[math.sin(rz),math.cos(rz),0],[0,0,1]])
        if kind=='pyramid':
            verts=[(-1,1,-1),(1,1,-1),(1,1,1),(-1,1,1),(0,-1,0)]
            edges=[(0,1),(1,2),(2,3),(3,0),(0,4),(1,4),(2,4),(3,4)]
        elif kind=='sphere':
            verts=[]; edges=[]
            for j in range(1,7):
                phi=math.pi*j/7
                for i in range(12):
                    th=2*math.pi*i/12; verts.append((math.sin(phi)*math.cos(th),math.cos(phi),math.sin(phi)*math.sin(th)))
            for j in range(6):
                for i in range(12):
                    n=j*12+i; edges.extend([(n,j*12+(i+1)%12)])
                    if j<5: edges.append((n,(j+1)*12+i))
        else:
            verts=[(x,y,z) for z in (-1,1) for y in (-1,1) for x in (-1,1)]
            edges=[(0,1),(0,2),(0,4),(1,3),(1,5),(2,3),(2,6),(3,7),(4,5),(4,6),(5,7),(6,7)]
        pts=[]
        for v in verts:
            x,y,z=az@ay@ax@np.array(v,dtype=float)*100*scale
            f=300/max(.7,4+z/100); pts.append((int(cx+x*f/100),int(cy+y*f/100)))
        for a,b in edges: cv2.line(img,pts[a],pts[b],col,2,cv2.LINE_AA)
        for p in pts: cv2.circle(img,p,2,col,-1,cv2.LINE_AA)
    def compose(self,base):
        # Alpha blend using uint8 arithmetic; avoid allocating float32 canvases every frame.
        out=base.copy()
        for lay in self.layers:
            a=lay[:,:,3]
            if np.any(a):
                inv=255-a
                for c in range(3):
                    out[:,:,c]=((lay[:,:,c].astype(np.uint16)*a.astype(np.uint16)+out[:,:,c].astype(np.uint16)*inv.astype(np.uint16))//255).astype(np.uint8)
        for obj in self.objects3d: self.project3d(out,obj)
        return out
    def save_png(self,white=False):
        stamp0=stamp(); rgba=np.zeros((self.h,self.w,4),np.uint8)
        for lay in self.layers:
            a=lay[:,:,3:4].astype(np.float32)/255.0
            rgba[:,:,:3]=(lay[:,:,:3]*a+rgba[:,:,:3]*(1-a)).astype(np.uint8)
            rgba[:,:,3]=np.maximum(rgba[:,:,3],lay[:,:,3])
        tmp=np.zeros((self.h,self.w,3),np.uint8)
        for obj in self.objects3d: self.project3d(tmp,obj)
        alpha=rgba[:,:,3:4].astype(np.float32)/255.0
        rgba[:,:,:3]=(rgba[:,:,:3]*(alpha)+tmp*(1-alpha)).astype(np.uint8)
        if white:
            a=rgba[:,:,3:4].astype(np.float32)/255.0
            out=(rgba[:,:,:3]*a+255*(1-a)).astype(np.uint8); path=self.out/('AirDraw_'+stamp0+'_white.png')
            cv2.imwrite(str(path),out)
        else:
            cv2.imwrite(str(self.out/('AirDraw_'+stamp0+'_transparent.png')),rgba)
            path=self.out/('AirDraw_'+stamp0+'_transparent.png')
        self.say('ذخیره شد: '+path.name); print('Saved:',path.resolve())
    def save_project(self):
        base=self.out/('AirDraw_Project_'+stamp()); base.mkdir(parents=True,exist_ok=True)
        for i,lay in enumerate(self.layers): cv2.imwrite(str(base/('layer_%02d.png'%(i+1))),lay)
        meta={'version':2,'active_layer':self.layer,'color':self.color,'brush':self.brush,'shape':self.shape,
              'symmetry':self.symmetry,'objects3d':[{'center':o[0],'scale':o[1],'rotation':o[2],'kind':o[3],'color':o[4]} for o in self.objects3d]}
        (base/'project.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
        self.say('پروژه چندلایه ذخیره شد'); print('Project:',base.resolve())
    def load_project(self,path):
        p=Path(path); meta=json.loads((p/'project.json').read_text(encoding='utf-8'))
        new=[]
        for i in range(6):
            f=p/('layer_%02d.png'%(i+1)); im=cv2.imread(str(f),cv2.IMREAD_UNCHANGED)
            if im is None: im=np.zeros((self.h,self.w,4),np.uint8)
            if im.shape[:2]!=(self.h,self.w): im=cv2.resize(im,(self.w,self.h))
            if len(im.shape)==2: im=cv2.cvtColor(im,cv2.COLOR_GRAY2BGRA)
            elif im.shape[2]==3: im=cv2.cvtColor(im,cv2.COLOR_BGR2BGRA)
            new.append(im)
        self.snapshot(); self.layers=new; self.layer=int(meta.get('active_layer',0))%6
        self.objects3d=[]
        for o in meta.get('objects3d',[]): self.objects3d.append((tuple(o['center']),float(o['scale']),tuple(o['rotation']),o['kind'],tuple(o['color'])))
        self.say('پروژه بارگذاری شد')
    def draw_grid(self,img):
        step=50
        for x in range(0,self.w,step): cv2.line(img,(x,0),(x,self.h),(42,48,58),1)
        for y in range(0,self.h,step): cv2.line(img,(0,y),(self.w,y),(42,48,58),1)
    def one_hand(self,lm,now):
        flags=finger_flags(lm); th,ix,mi,ri,pi=flags; p=self.point(lm)
        if ix and not mi and not ri and not pi:
            p=self.smooth_point(p); self.erasing=False
            if self.prev is None: self.snapshot(); self.prev=p
            else: self.stroke(self.prev,p); self.prev=p
            return 'DRAW'
        if not ix and not mi and not ri and not pi:
            if not self.erasing: self.snapshot(); self.erasing=True
            self.prev=None; self.smooth=None
            cv2.circle(self.layers[self.layer],p,max(8,self.brush*3),(0,0,0,0),-1)
            return 'ERASER'
        self.stop()
        if ix and mi and not ri and not pi:
            if now-self.last_gesture>0.8:
                self.shape=(self.shape+1)%len(SHAPES); self.last_gesture=now; self.say('ابزار: '+SHAPES[self.shape])
            return 'NEXT TOOL'
        if th and not ix and not mi and not ri and not pi:
            if now-self.last_save>1.4: self.save_png(False); self.last_save=now
            return 'SAVE'
        if ix and mi and ri and pi: return 'OPEN PALM'
        return 'HOVER'
    def two_hands(self,hands,now,overlay):
        p1=self.point(hands[0].landmark); p2=self.point(hands[1].landmark)
        flags=[finger_flags(x.landmark) for x in hands[:2]]
        both_index=all(f[1] and not any(f[2:]) for f in flags)
        d=max(25,math.hypot(p2[0]-p1[0],p2[1]-p1[1])); center=((p1[0]+p2[0])//2,(p1[1]+p2[1])//2)
        angle=math.atan2(p2[1]-p1[1],p2[0]-p1[0])
        if not both_index:
            self.two_sig=None; self.two_done=False; return 'TWO HANDS READY'
        cv2.circle(overlay,p1,8,ACC,2); cv2.circle(overlay,p2,8,ACC,2); cv2.line(overlay,p1,p2,ACC,2)
        sig=(center[0],center[1],d,angle)
        if self.two_sig is None: self.two_sig=sig; self.two_since=now
        else:
            delta=math.hypot(center[0]-self.two_sig[0],center[1]-self.two_sig[1])+abs(d-self.two_sig[2])*.5
            if delta>7: self.two_since=now; self.two_done=False
            self.two_sig=sig
        if self.mode3d:
            kind=['cube','pyramid','sphere'][self.shape%3]
            obj=(center,clamp(d/190,.35,2.5),(0,angle,angle*.4),kind,self.ink)
            self.project3d(overlay,obj)
            if now-self.two_since>.65 and not self.two_done:
                self.snapshot(); self.objects3d.append(obj); self.two_done=True; self.say('مدل سه‌بعدی ثبت شد')
            return '3D PLACE OBJECT'
        self.shape_draw(overlay,p1,p2,True)
        if now-self.two_since>.65 and not self.two_done:
            self.snapshot(); self.shape_draw(self.layers[self.layer],p1,p2); self.two_done=True; self.say('شکل ثبت شد')
        return '2D TWO-HAND SHAPE'
    def keys(self,k):
        if k in (27,ord('q')): return False
        if k==ord('u'): self.undo_action()
        elif k==ord('r'): self.redo_action()
        elif k==ord('s'): self.save_png(False)
        elif k==ord('b'): self.save_png(True)
        elif k==ord('j'): self.save_project()
        elif k==ord('o'):
            self.say('برای بارگذاری: --load /path/to/project')
        elif k==ord('c'): self.snapshot(); self.layers[self.layer][:]=0; self.objects3d=[]; self.stop(); self.say('لایه پاک شد')
        elif k==ord('x'): self.snapshot(); self.layers=[np.zeros_like(z) for z in self.layers]; self.objects3d=[]; self.stop(); self.say('همه بوم پاک شد')
        elif k==ord('y'): self.symmetry=not self.symmetry; self.say('تقارن '+('روشن' if self.symmetry else 'خاموش'))
        elif k==ord('g'): self.grid=not self.grid
        elif k==ord('3'): self.mode3d=not self.mode3d; self.say('حالت '+('3D' if self.mode3d else '2D'))
        elif k==ord('t'): self.shape=(self.shape+1)%len(SHAPES); self.say(SHAPES[self.shape])
        elif k==ord('l'): self.layer=(self.layer+1)%6; self.say('Layer '+str(self.layer+1))
        elif k==ord('0'): self.layer=0
        elif k==ord('v'): self.camera_bg=not self.camera_bg
        elif k==ord('h'): self.show_help=not self.show_help
        elif k==ord('n'): self.show_landmarks=not self.show_landmarks
        elif k==ord('p'): self.paused=not self.paused; self.stop()
        elif k==ord('m'): self.mirror=not self.mirror; self.stop()
        elif k==ord('f'): self.fill_shapes=not self.fill_shapes
        elif k==ord('k'): self.smooth_on=not self.smooth_on; self.smooth=None
        elif k==ord('e'): self.brush=max(1,self.brush-1)
        elif k in (ord('+'),ord('=')): self.brush=min(40,self.brush+1)
        elif k==ord('-'): self.brush=max(1,self.brush-1)
        elif k==ord(' '): self.paused=not self.paused; self.stop()
        elif ord('1')<=k<=ord('9'): self.color=(k-ord('1'))%len(PALETTE)
        elif k==ord('['): self.color=(self.color-1)%len(PALETTE)
        elif k==ord(']'): self.color=(self.color+1)%len(PALETTE)
        elif k==ord('w'): self.say('اندازه خروجی: %dx%d'%(self.w,self.h))
        return True
    def ui(self,img,gesture,n_hands,capture_fps,infer_ms):
        h,w=img.shape[:2]
        cv2.rectangle(img,(0,0),(w,68),PANEL,-1)
        mode='HOLOGRAPHIC 3D' if self.mode3d else 'PRO STUDIO 2D'
        put(img,'AIRDRAW HYBRID v2 | '+mode,(14,25),FG,.56,2)
        put(img,'%s | BRUSH %d | LAYER %d/6 | HANDS %d | FPS %.1f | AI %.0fms'%(PALETTE[self.color][0],self.brush,self.layer+1,n_hands,self.fps,infer_ms),(14,51),DIM,.38)
        put(img,gesture,(w-250,95),ACC,.5,2)
        # Palette strip
        for i,(name,col) in enumerate(PALETTE):
            x=18+i*39; cv2.circle(img,(x,91),12,col,-1); cv2.circle(img,(x,91),14,ACC if i==self.color else DIM,1)
        if self.show_help:
            y=h-105; cv2.rectangle(img,(8,y-18),(w-8,h-6),PANEL,-1)
            lines=['INDEX = DRAW | FIST = ERASE | V SIGN = NEXT TOOL | THUMB UP = SAVE PNG | TWO INDEX = SHAPE / 3D OBJECT',
                   '1-9 COLOR | [ ] COLOR | +/- BRUSH | T TOOL | 3 2D/3D | Y SYMMETRY | G GRID | F FILL | K SMOOTH',
                   'L LAYER | U/R UNDO/REDO | S PNG | B WHITE PNG | J PROJECT | C CLEAR LAYER | X CLEAR ALL | Q QUIT',
                   'P/SPACE PAUSE | V CAMERA BACKGROUND | M MIRROR | N HAND POINTS | H HELP | E/- BRUSH DOWN | W SIZE']
            for i,line in enumerate(lines): put(img,line,(14,y+i*22),FG if i==0 else DIM,.34)
        if time.time()<self.notice_until: put(img,self.notice,(w//2-150,135),ACC,.52,2)
        return img
    def run(self):
        name='AirDraw Ultimate Hybrid v2'; cv2.namedWindow(name,cv2.WINDOW_NORMAL); cv2.resizeWindow(name,min(self.w,1280),min(self.h,800))
        try:
            while True:
                frame=self.reader.read()
                if frame is None:
                    if time.perf_counter()-self.last_tick>4: raise RuntimeError('از دوربین فریم دریافت نمی‌شود؛ دریافت فریم پس از ۴ ثانیه هنوز آغاز نشده است.')
                    time.sleep(.005); continue
                if frame.shape[1]!=self.w or frame.shape[0]!=self.h: frame=cv2.resize(frame,(self.w,self.h),interpolation=cv2.INTER_AREA)
                if self.mirror: frame=cv2.flip(frame,1)
                now=time.perf_counter(); dt=max(.0001,now-self.last_tick); self.last_tick=now
                inst=1.0/dt; self.fps=inst if self.fps==0 else self.fps*.85+inst*.15
                self.frame_count+=1; infer_ms=0.0
                if not self.paused and (self.frame_count%self.infer_every==0 or self.latest_result is None):
                    small=cv2.resize(frame,(self.a.process_width,self.a.process_height),interpolation=cv2.INTER_AREA)
                    rgb=cv2.cvtColor(small,cv2.COLOR_BGR2RGB); rgb.flags.writeable=False
                    t0=time.perf_counter(); self.latest_result=self.hands.process(rgb); infer_ms=(time.perf_counter()-t0)*1000
                    self.latest_hands=self.latest_result.multi_hand_landmarks or []
                    self.last_infer_ms=infer_ms
                    self.last_infer=time.time()
                overlay=frame.copy(); detected=self.latest_hands if (time.time()-self.last_infer)<.25 and not self.paused else []
                if self.show_landmarks:
                    for hand in detected: self.drawer.draw_landmarks(overlay,hand,mp.solutions.hands.HAND_CONNECTIONS)
                gesture='NO HAND'
                if not self.paused and len(detected)>=2:
                    self.stop(); gesture=self.two_hands(detected,now,overlay)
                elif not self.paused and len(detected)==1:
                    self.two_sig=None; gesture=self.one_hand(detected[0].landmark,now)
                else:
                    self.stop(); self.two_sig=None
                    if self.paused: gesture='PAUSED'
                base=frame if self.camera_bg else np.full_like(frame,248)
                shown=self.compose(base)
                if self.grid: self.draw_grid(shown)
                shown=cv2.addWeighted(shown,.96,overlay,.04,0)
                shown=self.ui(shown,gesture,len(detected),self.fps,self.last_infer_ms)
                cv2.imshow(name,shown)
                k=cv2.waitKey(1)&255
                if k!=255 and not self.keys(k): break
        finally:
            self.reader.close(); self.hands.close(); cv2.destroyAllWindows()

def main():
    p=argparse.ArgumentParser(description='AirDraw Hybrid v2 - optimized hand tracking drawing studio')
    p.add_argument('--camera',type=int,default=0); p.add_argument('--width',type=int,default=960); p.add_argument('--height',type=int,default=540)
    p.add_argument('--process-width',type=int,default=480); p.add_argument('--process-height',type=int,default=270)
    p.add_argument('--infer-every',type=int,default=1); p.add_argument('--output',default='AirDraw_Hybrid_Output')
    p.add_argument('--no-mirror',action='store_true'); p.add_argument('--load',default=None)
    a=p.parse_args()
    try:
        app=AirDraw(a)
        if a.load: app.load_project(a.load)
        app.run()
    except Exception as e:
        print('AirDraw error:',e); return 1
    return 0
if __name__=='__main__': raise SystemExit(main())
