#include <metal_stdlib>
using namespace metal;

// Match OpenCV's BORDER_REFLECT_101, also on very narrow crops.
inline int mirror(int x, int n) {
    if (n <= 1) return 0;
    int t = abs(x) % (2*n-2);
    return min(t, 2*n-2-t);
}

kernel void chroma(device const packed_float3 *rgb [[buffer(0)]],
                   device const float2 *field [[buffer(2)]],
                   constant packed_float3 *offset [[buffer(4)]],
                   device float4 *base [[buffer(6)]],
                   uint2 p [[thread_position_in_grid]], uint2 size [[threads_per_grid]]) {
    uint i = p.y*size.x+p.x;
    float3 color = rgb[i];
    float y = dot(color, float3(.299f,.587f,.114f));
    float3 c = color-y;
    float3 bias = offset[int(clamp(rint(y),0.f,255.f))];
    float magnitude2 = dot(bias,bias);
    float weight = .28f + .72f*saturate(dot(c,bias)/(magnitude2+1.f));
    weight *= 1.f - field[i].y*saturate(1.f - 24.f/sqrt(magnitude2+1.f));
    c -= bias * weight;
    base[i] = float4(c,y);
}

// Config has the correction strengths and three padded symmetric Gaussian kernels.
struct Bands { float4 color; float4 detail; };
kernel void horizontal(constant float *cfg [[buffer(5)]],
                       device const float4 *base [[buffer(6)]],
                       device Bands *bands [[buffer(7)]],
                       uint2 pos [[thread_position_in_grid]], uint2 size [[threads_per_grid]]) {
    int2 p = int2(pos);
    float3 c = 0;
    float2 blur = 0;
    float lo = 256, hi = -1;
    for (int k=-15; k<=15; k++) {
        float4 v = base[p.y*size.x+mirror(p.x+k,size.x)];
        int a = abs(k);
        c += cfg[4+a]*v.xyz;
        blur += float2(cfg[20+a],cfg[36+a])*v.w;
        if (a<=3) { lo=min(lo,v.w); hi=max(hi,v.w); }
    }
    bands[p.y*size.x+p.x] = Bands{float4(c,0),float4(blur,lo,hi)};
}

kernel void finish(device const float *edges [[buffer(1)]],
                   device const float2 *regional [[buffer(2)]],
                   constant float *curve [[buffer(3)]],
                   constant float *cfg [[buffer(5)]],
                   device const float4 *base [[buffer(6)]],
                   device const Bands *bands [[buffer(7)]],
                   device packed_uchar3 *output [[buffer(8)]],
                   uint2 pos [[thread_position_in_grid]], uint2 size [[threads_per_grid]]) {
    int2 p = int2(pos);
    int i = p.y*size.x+p.x;
    float y = base[i].w;
    float3 c = base[i].xyz, smoothColor = 0;
    float2 blur = 0;
    float lo = 256, hi = -1;
    for (int k=-15; k<=15; k++) {
        Bands b = bands[mirror(p.y+k,size.y)*size.x+p.x];
        int a = abs(k);
        smoothColor += cfg[4+a]*b.color.xyz;
        blur += float2(cfg[20+a],cfg[36+a])*b.detail.xy;
        if (a<=3) { lo=min(lo,b.detail.z); hi=max(hi,b.detail.w); }
    }
    float face = regional[i].y, edge = edges[i];
    c += (smoothColor-c)*(cfg[0]*(1.f-.7f*edge));
    float vivid = saturate(1.f-max3(abs(c.r),abs(c.g),abs(c.b))/90.f);
    c *= 1.f+cfg[1]*vivid*(1.f-.88f*face);
    float detail = dot(y-blur,float2(.53f,.47f));
    float sharp = cfg[2]*edge*clamp(detail,-15.f,15.f)*(1.f+.12f*face);
    float tone = curve[int(clamp(rint(y),0.f,255.f))]+regional[i].x+clamp(sharp,lo-y-2,hi-y+2);
    float3 rgb = tone+c;
    float3 under = min(rgb-8.f,0.f), over = max(rgb-247.f,0.f);
    rgb = clamp(rgb,8.f,247.f)+under/(1.f-under/8.f)+over/(1.f+over/8.f);
    output[i] = uchar3(rint(rgb));
}

// 5×5 conv + two 1×1 convolutions. Four residuals per low resolution pixel.
kernel void upscale(device const float *gray [[buffer(0)]],
                    constant float *weights [[buffer(1)]],
                    device float4 *out [[buffer(8)]],
                    uint2 pos [[thread_position_in_grid]], uint2 size [[threads_per_grid]]) {
    int2 p = int2(pos);
    int i = p.y*size.x+p.x;
    float a[32], b[16];
    for (int j=0;j<32;j++) a[j]=weights[800+j];
    for (int k=0;k<25;k++) {
        int index = mirror(p.y+k/5-2,size.y)*size.x + mirror(p.x+k%5-2,size.x);
        float x = (gray[index]-gray[i])/64.f;
        for (int j=0;j<32;j++) a[j]+=x*weights[k*32+j];
    }
    for (int j=0;j<16;j++) {
        b[j]=weights[1344+j];
        for (int k=0;k<32;k++) b[j]+=max(a[k],0.f)*weights[832+k*16+j];
    }
    float4 value;
    for (int j=0;j<4;j++) {
        value[j]=weights[1424+j];
        for (int k=0;k<16;k++) value[j]+=max(b[k],0.f)*weights[1360+k*4+j];
    }
    out[i]=value*16.f;
}
