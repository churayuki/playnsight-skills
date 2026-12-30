"""Estimate horizontal average and launch speed from measured court distance and PTS."""
import math


def estimate(hit, bounce, distance, height=2.6, cd=.58):
    if not all(type(x) in (int,float) and math.isfinite(x) for x in (hit,bounce,distance,height,cd)):
        raise ValueError('速度の入力は数値です')
    t=bounce-hit
    if not (hit>=0 and .15<t<2.5 and 3<distance<30 and 1<height<4 and .1<cd<1.5):
        raise ValueError('サーブ計測値を再確認してください')
    drag=.5*1.2*cd*math.pi*.0335**2/.0577
    def residual(v,z):
        x,y,dt=0,height,t/160
        for _ in range(160):
            a=drag*math.hypot(v,z)
            p,q=v-.5*dt*a*v,z-.5*dt*(9.81+a*z)
            a=drag*math.hypot(p,q)
            x+=dt*p
            y+=dt*q
            v-=dt*a*p
            z-=dt*(9.81+a*q)
        return x-distance,y-.0335
    u=distance/t*(1+drag*distance/2)
    w=(.0335-height)/t+.5*9.81*t
    for _ in range(5):
        a,b=residual(u,w)
        c,e=residual(u+.001,w)
        f,j=residual(u,w+.001)
        determinant=(c-a)*(j-b)-(e-b)*(f-a)
        u-=.001*(a*j-b*f)/determinant
        w-=.001*(b*c-a*e)/determinant
    return dict(hit=hit,bounce=bounce,distance=distance,height=height,cd=cd,
                flightSec=round(t,4),averageHorizontalKmh=round(3.6*distance/t,1),
                estimatedInitialKmh=10*round(.36*math.hypot(u,w)))
