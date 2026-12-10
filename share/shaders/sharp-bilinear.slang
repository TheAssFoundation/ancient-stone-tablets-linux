#version 450

// Pixel-art scaler: every source pixel stays a flat, sharp block. Only where
// an output pixel straddles two source pixels (non-integer scale factors, here
// the horizontal 4:3 stretch) is that single pixel blended, so columns keep an
// even width instead of alternating between two widths. At integer scale
// factors this is exactly nearest-neighbour.

layout(push_constant) uniform Push
{
    vec4 SourceSize;
    vec4 OriginalSize;
    vec4 OutputSize;
    uint FrameCount;
} params;

layout(std140, set = 0, binding = 0) uniform UBO
{
    mat4 MVP;
} global;

#pragma stage vertex
layout(location = 0) in vec4 Position;
layout(location = 1) in vec2 TexCoord;
layout(location = 0) out vec2 vTexCoord;

void main()
{
    gl_Position = global.MVP * Position;
    vTexCoord = TexCoord;
}

#pragma stage fragment
layout(location = 0) in vec2 vTexCoord;
layout(location = 0) out vec4 FragColor;
layout(set = 0, binding = 2) uniform sampler2D Source;

void main()
{
    vec2 texel = vTexCoord * params.SourceSize.xy;
    vec2 scale = max(params.OutputSize.xy * params.SourceSize.zw, vec2(1.0));
    vec2 base = floor(texel);
    vec2 centred = texel - base - 0.5;
    vec2 flat_region = 0.5 - 0.5 / scale;
    vec2 blend = (centred - clamp(centred, -flat_region, flat_region)) * scale + 0.5;
    FragColor = vec4(texture(Source, (base + blend) * params.SourceSize.zw).rgb, 1.0);
}
