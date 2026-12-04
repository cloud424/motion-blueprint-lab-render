#!/usr/bin/env python3
"""Original moving engineering and craft cutaways, not stock footage."""
import math
from PIL import ImageDraw, ImageFont

CYAN="#51e0e5"; GOLD="#f7c36c"; INK="#eaf6f7"; MUTE="#acc6d1"; PANEL="#102d43"; HOT="#e77b3d"
SUPPORTED={"glass_batch_melt","glass_blowpipe","glass_annealing","robot_kinematics","robot_encoder_feedback","robot_gripper_contact"}
def f(px,b=True): return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans"+("-Bold" if b else "")+".ttf",px)
def txt(d,x,y,s,size=20,fill=INK,anchor=None):d.text((int(x),int(y)),s,font=f(size),fill=fill,anchor=anchor)
def line(d,pts,color,width=5):d.line([(int(x),int(y)) for x,y in pts],fill=color,width=width,joint="curve")
def circle(d,x,y,r,fill,outline=None,w=2):d.ellipse((int(x-r),int(y-r),int(x+r),int(y+r)),fill=fill,outline=outline,width=w)
def arrow(d,a,b,color=CYAN,w=6):
    ax,ay=a;bx,by=b;theta=math.atan2(by-ay,bx-ax);head=15
    line(d,[a,b],color,w)
    d.polygon([(bx,by),(bx-head*math.cos(theta-.48),by-head*math.sin(theta-.48)),(bx-head*math.cos(theta+.48),by-head*math.sin(theta+.48))],fill=color)
def box(d,coords,fill=PANEL,outline=CYAN,r=12,w=3):d.rounded_rectangle(coords,radius=r,fill=fill,outline=outline,width=w)

def draw(d,kind,t,duration):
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
    else: raise ValueError("Unknown original mechanism "+kind)
