#!/usr/bin/env python3
"""Original moving engineering and craft cutaways, not stock footage."""
import math
from PIL import ImageDraw, ImageFont

CYAN="#51e0e5"; GOLD="#f7c36c"; INK="#eaf6f7"; MUTE="#acc6d1"; PANEL="#102d43"; HOT="#e77b3d"
SUPPORTED={"loom_shed","loom_shuttle","loom_reed","glass_batch_melt","glass_blowpipe","glass_annealing","robot_kinematics","robot_encoder_feedback","robot_gripper_contact","paper_fiber_dispersion","paper_screen_drainage","paper_press_dewater","fff_hotend_flow","fff_slice_deposition","fff_layer_bond"}
def f(px,b=True): return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans"+("-Bold" if b else "")+".ttf",px)
def txt(d,x,y,s,size=20,fill=INK,anchor=None):d.text((int(x),int(y)),s,font=f(size),fill=fill,anchor=anchor)
def line(d,pts,color,width=5):d.line([(int(x),int(y)) for x,y in pts],fill=color,width=width,joint="curve")
def circle(d,x,y,r,fill,outline=None,w=2):d.ellipse((int(x-r),int(y-r),int(x+r),int(y+r)),fill=fill,outline=outline,width=w)
def arrow(d,a,b,color=CYAN,w=6):
    ax,ay=a;bx,by=b;theta=math.atan2(by-ay,bx-ax);head=15
    line(d,[a,b],color,w)
    d.polygon([(bx,by),(bx-head*math.cos(theta-.48),by-head*math.sin(theta-.48)),(bx-head*math.cos(theta+.48),by-head*math.sin(theta+.48))],fill=color)
def box(d,coords,fill=PANEL,outline=CYAN,r=12,w=3):d.rounded_rectangle(coords,radius=r,fill=fill,outline=outline,width=w)

def _loom_smooth(x):
    x=max(0.0,min(1.0,x))
    return x*x*(3-2*x)

def _loom_motion(d,kind,t,duration):
    t=max(0.0,min(float(t),float(duration)))
    box(d,(56,370,664,725),"#18394c","#74a0ad",18,3)
    if kind=="loom_shed":
        txt(d,360,315,"HEDDLES OPEN A PATH",26,anchor="ma")
        wave=(t/6.8)%1.0
        gap=64*_loom_smooth(wave/.23)*(1-_loom_smooth((wave-.73)/.27))
        txt(d,360,395,"SIDE VIEW: TWO GROUPS OF WARP",18,MUTE,anchor="ma")
        for n,x in enumerate(range(128,593,24)):
            if n in (0,19):d.rounded_rectangle((x-12,465,x+12,660),radius=5,fill="#a86c49")
        for j in range(6):
            c=CYAN if j%2==0 else GOLD
            y=553+j*4
            gy=y+(-gap if j%2==0 else gap)
            line(d,[(133,563),(340+j*7,gy),(586,563)],c,5)
            d.rectangle((335+j*7,gy-11,345+j*7,gy+11),outline=INK,width=1)
        if gap>26:txt(d,445,565,"SHED",21,INK,anchor="mm")
        txt(d,360,747,"Alternate warp groups separate",20,INK,anchor="ma")
    elif kind=="loom_shuttle":
        txt(d,360,315,"SHUTTLE CARRIES THE WEFT",25,anchor="ma")
        txt(d,360,395,"TOP VIEW ACROSS THE OPEN SHED",18,MUTE,anchor="ma")
        period=5.8
        pick=int(t/period)
        phase=(t%period)/period
        direction=1 if pick%2==0 else -1
        u=_loom_smooth((phase-.10)/.79)
        x=162+396*(u if direction==1 else 1-u)
        y=569
        for j in range(13):
            q=123+j*39;c=CYAN if j%2==0 else GOLD
            line(d,[(q,445),(q,515-12*(j%2))],c,5)
            line(d,[(q,633+12*(j%2)),(q,677)],c,5)
        orange="#f09575"
        if pick:
            # Show previous completed pick separately from the thread currently being paid out.
            line(d,[(116,622),(605,622)],"#bc7966",4)
        anchor=114 if direction==1 else 606
        line(d,[(anchor,y),(x,y)],orange,7)
        hull=[(-62,0),(-37,-27),(34,-27),(62,0),(34,27),(-37,27)]
        d.polygon([(x+direction*q,y+r) for q,r in hull],fill=GOLD,outline="#945e38",width=4)
        box(d,(x-23,y-10,x+22,y+10),"#7d3e34","#ffca8d",6,2)
        for j in range(-15,17,7):line(d,[(x+j,y-6),(x+j+6,y+6)],orange,2)
        # Thread leaves the bobbin eye and returns to the bank of this pass.
        line(d,[(x-direction*15,y),(x-direction*38,y),(x-direction*52,y)],"#ffedc9",3)
        txt(d,360,747,"The shuttle leaves a crossing thread",20,INK,anchor="ma")
    else:
        txt(d,360,315,"REED PACKS EACH NEW ROW",25,anchor="ma")
        txt(d,360,395,"TOP VIEW: REED AND FABRIC EDGE",18,MUTE,anchor="ma")
        v=t/2.8;k=min(4,int(v));phase=v%1.0
        progress=_loom_smooth((phase-.15)/.34)*(1-_loom_smooth((phase-.57)/.40))
        edge=629-k*18
        for j in range(12):
            x=113+j*45
            line(d,[(x,461),(x,696)],CYAN,4)
        d.rectangle((112,edge,608,701),fill="#a56b55")
        for y in range(edge+6,701,9):
            for j in range(12):
                x=113+j*44
                line(d,[(x,y),(min(607,x+24),y)],GOLD if (j+(y-edge)//9)%2 else "#f8cba4",3)
        y=int(475+(edge-492)*progress)
        box(d,(87,y-10,629,y+9),"#517c88",INK,5,2)
        line(d,[(111,edge-8),(607,edge-8)],"#f09575",5)
        txt(d,360,747,"Repeated rows build the woven cloth",20,INK,anchor="ma")
    txt(d,360,781,"ORIGINAL CONCEPTUAL DIAGRAM",15,MUTE,anchor="ma")

def draw(d,kind,t,duration):
    if kind in {"loom_shed","loom_shuttle","loom_reed"}:
        _loom_motion(d,kind,t,duration);return
    u=max(0,min(1,t/duration))
    if kind=="glass_batch_melt":
        txt(d,360,312,"BATCH TO MOLTEN GLASS",24,anchor="ma")
        for i,(label,color) in enumerate([("SILICA","#d7c099"),("FLUX","#a9d9e5"),("LIME","#edf0d2")]):
            x=125+i*235
            box(d,(x-82,366,x+82,443),"#254858",color)
            txt(d,x,395,label,18,color,anchor="ma")
            arrow(d,(x,444),(360+(i-1)*65,510),color,5)
            for j in range(10):
                z=(u*2.6+j*.1)%1
                xx=x+(360+(i-1)*65-x)*z; yy=450+67*z
                circle(d,xx,yy,4,color)
        box(d,(150,505,570,742),"#413129",GOLD,20)
        d.polygon([(184,535),(536,535),(495,710),(225,710)],fill="#465f65",outline=INK,width=4)
        h=665-int(91*u); wave=[(202+(316*k/40),h+5*math.sin(k*.45+t*2)) for k in range(41)]
        d.polygon(wave+[(497,705),(223,705)],fill=HOT)
        for i in range(12):
            x=246+(i*37)%235;y=680-((t*27+i*19)%max(10,680-h))
            circle(d,x,y,3+int(i%3),"#ffc76a")
        for i in range(4):
            x=244+i*79;arrow(d,(x,746),(x,716),GOLD,6)
        txt(d,360,759,"HEAT + FLUX HELP THE BATCH MELT",17,GOLD,anchor="ma")
        txt(d,360,785,"Conceptual furnace; not a measured recipe",15,MUTE,anchor="ma")
    elif kind=="glass_blowpipe":
        txt(d,360,312,"BLOWPIPE: EXPANDING A BUBBLE",23,anchor="ma")
        box(d,(58,390,660,709),"#153446","#78abb4",16)
        d.rectangle((80,527,340,553),fill="#aabcc5",outline=INK,width=3)
        d.rectangle((80,536,340,544),fill="#152b40")
        cx=392+int(55*u);cy=540;r=38+int(78*u)
        outer=(cx-r,cy-r,cx+r,cy+r)
        d.ellipse(outer,fill="#a3542d",outline=GOLD,width=6)
        wall=max(9,int(19-10*u))
        d.ellipse((cx-r+wall,cy-r+wall,cx+r-wall,cy+r-wall),fill="#3d3d46",outline="#f7b56a",width=2)
        d.rectangle((328,532,cx-r+wall+7,549),fill="#3d3d46")
        for j in range(5):
            x=91+(j*48+t*74)%225
            arrow(d,(x,540),(min(x+22,326),540),CYAN,4)
        for a in [0,math.pi/2,-math.pi/2]:
            rr=max(10,r-wall-12)
            arrow(d,(cx+(rr-24)*math.cos(a),cy+(rr-24)*math.sin(a)),(cx+rr*math.cos(a),cy+rr*math.sin(a)),CYAN,4)
        txt(d,99,448,"AIR THROUGH PIPE",16,CYAN)
        txt(d,360,728,"Hot glass stretches as air enters",20,INK,anchor="ma")
        txt(d,360,767,"Section view; shape and wall thickness vary",16,MUTE,anchor="ma")
    elif kind=="glass_annealing":
        txt(d,360,312,"ANNEALING: CONTROLLED COOLING",23,anchor="ma")
        box(d,(70,363,650,741),"#163448","#7696a6",18)
        txt(d,360,379,"GLASS WALL CROSS-SECTION",17,MUTE,anchor="ma")
        # Conceptual cooling field: surface cools first, core follows.
        # Color is illustrative, not measured temperature.
        def shade(v):
            cold=(65,145,174);hot=(250,142,53)
            return tuple(int(cold[i]+(hot[i]-cold[i])*max(0,min(1,v))) for i in range(3))
        core=math.exp(-3.0*u);surface=math.exp(-3.7*u)
        for i in range(28):
            frac=i/27
            v=surface+(core-surface)*frac
            d.rounded_rectangle((166+i*4,419+i*1,554-i*4,527-i*1),radius=max(2,16-i//2),fill=shade(v))
        txt(d,360,471,"CORE",19,INK,anchor="mm")
        for k in range(5):
            xx=190+k*85
            travel=(t*.85+k*.17)%1
            length=12+19*(1-u)
            arrow(d,(xx,414-travel*18),(xx,414-travel*18-length),GOLD,4)
            arrow(d,(xx,532+travel*18),(xx,532+travel*18+length),GOLD,4)
        txt(d,360,559,"SURFACE LOSES HEAT",16,GOLD,anchor="ma")
        left,top,right,bottom=120,595,608,710
        line(d,[(left,top),(left,bottom),(right,bottom)],MUTE,2)
        pts1=[];pts2=[]
        for k in range(100):
            p=k/99;x=left+p*(right-left)
            pts1.append((x,bottom-8-math.exp(-3.7*p)*95))
            pts2.append((x,bottom-8-math.exp(-3.0*p)*95))
        line(d,pts1,"#375568",2);line(d,pts2,"#375568",2)
        idx=max(1,min(99,int(u*99)))
        line(d,pts1[:idx+1],GOLD,5);line(d,pts2[:idx+1],CYAN,5)
        circle(d,*pts1[idx],6,GOLD);circle(d,*pts2[idx],6,CYAN)
        txt(d,130,574,"TEMPERATURE",15,MUTE)
        txt(d,605,714,"TIME",15,MUTE,anchor="ra")
        txt(d,360,755,"Slow cooling reduces temperature differences",17,INK,anchor="ma")
        txt(d,360,782,"Conceptual illustration, not measured values",15,MUTE,anchor="ma")
    elif kind=="robot_kinematics":
        txt(d,360,312,"JOINT ANGLES SET THE TOOL POSITION",21,anchor="ma")
        box(d,(66,370,654,730),"#18384a","#77a9b6",18)
        base=(180,655)
        def coords(p):
            a=-1.50+.72*math.sin(p*2*math.pi);b=.74+.53*math.sin(p*2*math.pi+.8)
            joint=(base[0]+185*math.cos(a),base[1]+185*math.sin(a))
            tip=(joint[0]+132*math.cos(a+b),joint[1]+132*math.sin(a+b))
            return joint,tip
        trail=[coords(k/100)[1] for k in range(101)]
        line(d,trail,"#477d8c",3)
        joint,tip=coords(u)
        line(d,[base,joint],"#e2bd78",23);line(d,[joint,tip],"#82c6d1",20)
        circle(d,*base,23,"#153444",INK,4);circle(d,*joint,19,"#153444",INK,4)
        circle(d,*tip,12,GOLD,INK)
        txt(d,base[0]-45,base[1]+30,"JOINT 1",15,GOLD)
        txt(d,joint[0]+20,joint[1]-31,"JOINT 2",15,CYAN)
        txt(d,tip[0]+17,tip[1]-22,"TOOL",16,INK)
        txt(d,360,751,"Joint angles + link geometry = tool position",16,INK,anchor="ma")
        txt(d,360,779,"Simplified two-link planar arm",16,MUTE,anchor="ma")
    elif kind=="robot_encoder_feedback":
        txt(d,360,312,"CLOSED-LOOP POSITION CONTROL",22,anchor="ma")
        box(d,(70,375,650,735),"#173748","#7a9cac",18)
        for x,label,col in [(165,"TARGET",GOLD),(360,"CONTROLLER",CYAN),(555,"MOTOR",INK)]:
            box(d,(x-83,399,x+83,461),"#294956",col)
            txt(d,x,420,label,16,col,anchor="ma")
        arrow(d,(249,430),(276,430),GOLD);arrow(d,(444,430),(470,430),CYAN)
        # Three step commands, with a continuous first-order illustrative response.
        # The moving shaft/encoder is the measured position, not decorative motion.
        q=0.08; target=q; prev=0.0
        for at,command in [(0.0,0.84),(duration*0.34,0.28),(duration*0.67,0.93)]:
            if t<at:break
            q=target+(q-target)*math.exp(-(at-prev)/1.5)
            target=command;prev=at
        q=target+(q-target)*math.exp(-max(0,t-prev)/1.5)
        center=(360,599);radius=99
        circle(d,*center,radius,"#112638",MUTE,3)
        for j in range(7):
            angle=math.radians(150+40*j)
            a=(360+84*math.cos(angle),599+84*math.sin(angle))
            b=(360+94*math.cos(angle),599+94*math.sin(angle))
            line(d,[a,b],MUTE,3)
        def pointer(value,length):
            angle=math.radians(150+240*value)
            return (360+length*math.cos(angle),599+length*math.sin(angle))
        a0,a1=sorted((150+240*target,150+240*q))
        d.pieslice((264,503,456,695),start=a0,end=a1,fill="#936337")
        line(d,[center,pointer(target,94)],GOLD,9)
        circle(d,*pointer(target,94),6,GOLD)
        arrow(d,center,pointer(q,79),CYAN,12)
        circle(d,*center,11,INK)
        txt(d,360,704,"JOINT / ENCODER ANGLE",16,INK,anchor="ma")
        txt(d,164,505,"COMMAND",15,GOLD,anchor="ma")
        txt(d,164,529,f"{target*120:.0f} deg",24,GOLD,anchor="ma")
        txt(d,164,580,"MEASURED",15,CYAN,anchor="ma")
        txt(d,164,604,f"{q*120:.0f} deg",24,CYAN,anchor="ma")
        txt(d,555,500,"ERROR",15,INK,anchor="ma")
        txt(d,555,523,f"{(target-q)*120:+.0f} deg",22,GOLD,anchor="ma")
        box(d,(505,582,604,625),"#294956",CYAN)
        txt(d,555,595,"ENCODER",13,CYAN,anchor="ma")
        line(d,[(555,462),(555,475),(470,475)],INK,5);arrow(d,(470,475),(437,526),INK,5)
        line(d,[(459,599),(502,599)],CYAN,5)
        line(d,[(555,625),(555,684),(480,684),(480,491),(360,491)],CYAN,4)
        arrow(d,(360,491),(360,465),CYAN,4)
        # Pulse traverses the feedback wire while position is measured and corrected.
        z=(t*.75)%1
        pts=[(555,625),(555,684),(480,684),(480,491),(360,491),(360,465)]
        lengths=[math.hypot(b[0]-a[0],b[1]-a[1]) for a,b in zip(pts,pts[1:])]
        dist=z*sum(lengths)
        for a,b,ln in zip(pts,pts[1:],lengths):
            if dist<=ln:
                k=dist/ln;circle(d,a[0]+k*(b[0]-a[0]),a[1]+k*(b[1]-a[1]),7,CYAN);break
            dist-=ln
        txt(d,360,750,"Measure, compare, correct, repeat",20,INK,anchor="ma")
        txt(d,360,779,"Illustrative position response; real gains vary",15,MUTE,anchor="ma")
    elif kind=="robot_gripper_contact":
        txt(d,360,312,"GRIP, CONTACT AND LIFT",23,anchor="ma")
        box(d,(69,372,651,735),"#183648","#8ba7b3",18)
        close=min(1,u*2.1); lift=max(0,(u-.51)/.49)
        y=455-80*lift; jaw=110-48*close
        d.rectangle((289,y-32,431,y+5),fill="#a6bdc4",outline=INK,width=3)
        d.rectangle((360-jaw-18,y,360-jaw+18,y+165),fill="#8fb0b7",outline=INK,width=3)
        d.rectangle((360+jaw-18,y,360+jaw+18,y+165),fill="#8fb0b7",outline=INK,width=3)
        oy=575-80*lift if close>=.98 else 575
        d.rounded_rectangle((316,oy-31,404,oy+62),radius=8,fill="#b77743",outline=GOLD,width=3)
        if close>=.98:
            arrow(d,(288,oy),(317,oy),GOLD,5);arrow(d,(432,oy),(403,oy),GOLD,5)
            arrow(d,(326,oy+25),(326,oy-13),CYAN,4);arrow(d,(394,oy+25),(394,oy-13),CYAN,4)
            arrow(d,(360,oy+64),(360,oy+103),MUTE,5)
        txt(d,360,750,"Contact force and friction support the load",18,INK,anchor="ma")
        txt(d,360,778,"Simplified parallel-jaw gripper",16,MUTE,anchor="ma")
    elif kind=='paper_fiber_dispersion':
        txt(d,360,312,'SEPARATING AND DISPERSING FIBERS',21,anchor='ma')
        box(d,(62,370,658,730),'#173748','#78a6ad',18)
        d.rectangle((90,457,630,695),fill='#245b75',outline=INK,width=3)
        # Broad fibre bundles break apart as the agitator sweeps the vat.
        for i in range(8):
            a=i*math.pi/4+t*.67; rr=35+145*u
            x=360+rr*math.cos(a);y=574+(rr*.5)*math.sin(a)
            r=35-22*u
            for j in range(9):
                b=j*.7+a
                dx=r*math.cos(b);dy=r*.78*math.sin(b)
                line(d,[(x+dx-17*math.cos(b),y+dy-17*math.sin(b)),(x+dx,y+dy),(x+dx+19*math.cos(b+.3),y+dy+19*math.sin(b+.3))],GOLD,7)
        # Reciprocating paddle represents bulk agitation, not a specified historic machine.
        x=360+174*math.sin(t*1.55)
        d.rectangle((x-12,388,x+12,548),fill='#b8c9ca',outline=INK,width=3)
        d.rounded_rectangle((x-60,530,x+60,604),radius=11,fill='#7199a5',outline=CYAN,width=4)
        arrow(d,(135,434),(220,434),CYAN,5);arrow(d,(585,434),(500,434),CYAN,5)
        txt(d,360,750,'Water carries the separated fibers',20,INK,anchor='ma')
        txt(d,360,779,'Schematic mixing; not microscopic scale',15,MUTE,anchor='ma')
    elif kind=='paper_screen_drainage':
        txt(d,360,312,'A SHEET FORMS AS WATER DRAINS',22,anchor='ma')
        box(d,(62,370,658,730),'#173748','#78a6ad',18)
        d.rectangle((93,576,627,696),fill='#245b75',outline=MUTE,width=3)
        y=618-185*u
        d.rounded_rectangle((112,y-17,608,y+23),radius=7,fill='#8a5c34',outline=GOLD,width=5)
        d.rectangle((136,y-7,584,y+8),fill='#96adb6')
        for x in range(140,582,15):line(d,[(x,y-8),(x,y+9)],'#385466',2)
        d.rectangle((136,y-32,584,y-12),fill='#d0bd8f')
        for i in range(55):
            x=145+(i*47)%424;yy=y-29-(i*19)%16
            line(d,[(x-8,yy),(x+7,yy-4),(x+13,yy+3)],'#e9dfb8',3)
        for j in range(16):
            x=145+j*28;extent=max(12,115*(1-u))
            yy=y+24+((t*104+j*29)%extent)
            if yy<692:line(d,[(x,yy),(x, min(yy+26,692))],CYAN,6)
        arrow(d,(99,587),(99,438),GOLD,5)
        txt(d,360,386,'RAISE THE MOULD',17,GOLD,anchor='ma')
        txt(d,360,750,'Mesh retains fibers while water drains',19,INK,anchor='ma')
        txt(d,360,779,'Simplified section through the forming screen',15,MUTE,anchor='ma')
    elif kind=='paper_press_dewater':
        txt(d,360,312,'PRESSING WATER FROM WET SHEETS',22,anchor='ma')
        box(d,(62,370,658,730),'#173748','#78a6ad',18)
        d.rectangle((113,677,607,699),fill='#6e5540',outline=GOLD,width=3)
        d.rectangle((125,397,148,677),fill='#9e8060');d.rectangle((572,397,595,677),fill='#9e8060')
        d.rectangle((113,391,607,423),fill='#9e8060',outline=GOLD,width=3)
        top=435+180*u;bottom=670;h=(bottom-top)/10
        for i in range(10):
            y=top+i*h;d.rectangle((178,y,542,y+h-1),fill='#d8d2af' if i%2==0 else '#57879a',outline='#263e4b')
        d.rectangle((158,top-28,562,top),fill='#99744f',outline=GOLD,width=4)
        d.rectangle((348,423,372,max(423,top-28)),fill='#b4b9b6')
        for j in range(5):
            y=top+5+(bottom-top-10)*j/4;z=(t*.9+j*.14)%1
            arrow(d,(174-48*z,y),(151-48*z,y+10),CYAN,5);arrow(d,(546+48*z,y),(569+48*z,y+10),CYAN,5)
        txt(d,360,750,'The press squeezes water from the stack',18,INK,anchor='ma')
        txt(d,360,779,'One traditional felt-and-sheet arrangement',15,MUTE,anchor='ma')
    elif kind=='fff_hotend_flow':
        txt(d,360,312,'FILAMENT THROUGH A HEATED NOZZLE',21,anchor='ma')
        box(d,(62,370,658,730),'#173748','#78a6ad',18)
        # Moving-head example: the heated nozzle travels relative to the bed.
        x=155+405*u
        for dx in (-50,50):
            cx=x+dx;circle(d,cx,444,39,'#65889a',INK,3)
            for k in range(8):
                a=k*math.pi/4+(1 if dx<0 else -1)*t*3
                line(d,[(cx,444),(cx+33*math.cos(a),444+33*math.sin(a))],'#203b4d',7)
        d.rectangle((x-11,381,x+11,560),fill=GOLD)
        box(d,(x-83,485,x+83,580),'#92502c',HOT,10,5)
        d.rectangle((x-13,488,x+13,580),fill='#ff9b4e')
        d.polygon([(x-57,580),(x+57,580),(x+13,640),(x-13,640)],fill='#b6a07a',outline=INK)
        d.polygon([(x-13,578),(x+13,578),(x+5,640),(x-5,640)],fill=HOT)
        for j in range(5):
            yy=386+((t*88+j*51)%249);arrow(d,(x,yy),(x,min(yy+20,640)),CYAN,5)
        d.rectangle((94,667,626,696),fill='#819ba5',outline=INK,width=3)
        d.rounded_rectangle((105,643,max(130,x),666),radius=9,fill=HOT,outline=GOLD,width=3)
        arrow(d,(x,605),(min(x+28,620),605),CYAN,4)
        txt(d,360,750,'Heated polymer is deposited along a path',18,INK,anchor='ma')
        txt(d,360,779,'Moving-head example; temperatures vary',15,MUTE,anchor='ma')
    elif kind=='fff_slice_deposition':
        txt(d,360,312,'A TOOLPATH BUILDS ONE LAYER AT A TIME',20,anchor='ma')
        box(d,(62,370,658,730),'#173748','#78a6ad',18)
        cycles=min(5.999,u*6);layers=int(cycles);v=cycles-layers
        def xy(x,y,z):return (120+x+.46*y,685-.43*y-z)
        d.polygon([xy(0,0,0),xy(380,0,0),xy(380,250,0),xy(0,250,0)],fill='#42606d',outline=INK)
        for i in range(layers):
            z=i*26+5;d.polygon([xy(30,22,z),xy(350,22,z),xy(350,215,z),xy(30,215,z)],fill='#a65f36',outline=GOLD)
        z=layers*26+5;points=[]
        for i in range(8):
            y=22+i*27.5;points.extend([(30 if i%2==0 else 350,y),(350 if i%2==0 else 30,y)])
        k=v*(len(points)-1);j=min(len(points)-2,int(k));frac=k-j
        a,b=points[j],points[j+1];pos=(a[0]+(b[0]-a[0])*frac,a[1]+(b[1]-a[1])*frac)
        line(d,[xy(x,y,z) for x,y in points[:j+1]+[pos]],HOT,16)
        x,y=xy(*pos,z)
        d.polygon([(x-35,y-92),(x+35,y-92),(x+18,y-28),(x,y),(x-18,y-28)],fill='#a4bdc4',outline=INK)
        txt(d,91,387,f'LAYER {layers+1}',19,GOLD)
        txt(d,360,750,'Each programmed layer supports the next',18,INK,anchor='ma')
        txt(d,360,779,'Illustrative toolpath; layers not to scale',15,MUTE,anchor='ma')
    elif kind=='fff_layer_bond':
        txt(d,360,312,'WHY LAYERS MUST BOND',24,anchor='ma')
        box(d,(62,370,658,730),'#173748','#78a6ad',18)
        x=155+410*u
        d.rounded_rectangle((108,579,612,665),radius=30,fill='#4d859b',outline=CYAN,width=4)
        d.rounded_rectangle((108,494,max(155,x),587),radius=25,fill='#bd6a3c',outline=GOLD,width=4)
        for i in range(17):
            xx=123+i*27
            if xx>x-10:continue
            z=min(1,(x-xx)/140);col=tuple(int(a+(b-a)*z) for a,b in zip((247,177,82),(157,91,55)))
            d.rectangle((xx,508,min(xx+26,x-5),568),fill=col)
            pts=[(xx+8*math.sin(k*.8+i),560+k*7) for k in range(8)]
            line(d,pts,GOLD if z<.8 else '#8ac2c9',4)
        d.rectangle((x-34,393,x+34,461),fill='#9ab6bf',outline=INK,width=3)
        d.polygon([(x-34,461),(x+34,461),(x+10,505),(x-10,505)],fill='#a6a58b',outline=INK)
        txt(d,360,685,'INTERFACE: CONTACT + HEAT TRANSFER',16,CYAN,anchor='ma')
        txt(d,360,750,'Bond strength depends on the interface',18,INK,anchor='ma')
        txt(d,360,779,'Conceptual polymer contact, not a measurement',15,MUTE,anchor='ma')
    else: raise ValueError("Unknown original mechanism "+kind)
