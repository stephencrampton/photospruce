// Compiled into the iOS executable and the Mac runtime. One command per tile.
// The Python caller owns contiguous input and output arrays for the whole call.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

__attribute__((used,visibility("default")))
int spruceMetal(const char *source, unsigned w, unsigned h, unsigned count,
                const void **inputs, const size_t *lengths, void *result, size_t bytes) {
    @autoreleasepool {
        static id<MTLDevice> device;
        static id<MTLCommandQueue> queue;
        static id<MTLComputePipelineState> pipelines[4];
        static dispatch_once_t once;
        dispatch_once(&once, ^{
            device = MTLCreateSystemDefaultDevice();
            if (!device) return;
            queue = [device newCommandQueue];
            NSError *error = nil;
            MTLCompileOptions *options = [MTLCompileOptions new];
            options.fastMathEnabled = NO;
            id<MTLLibrary> library = [device newLibraryWithSource:@(source) options:options error:&error];
            NSArray *names = @[@"chroma", @"horizontal", @"finish", @"upscale"];
            for (int i = 0; i < 4 && library; ++i) {
                id<MTLFunction> fn = [library newFunctionWithName:names[i]];
                if (fn) pipelines[i] = [device newComputePipelineStateWithFunction:fn error:&error];
            }
            if (error) NSLog(@"PhotoSpruce Metal: %@", error);
        });
        if (!queue || (count != 2 && count != 6)) return 0;
        id<MTLCommandBuffer> command = [queue commandBuffer];
        id<MTLBuffer> buffers[9];
        for (unsigned i = 0; i < count; ++i) {
            buffers[i] = [device newBufferWithBytes:inputs[i] length:lengths[i] options:MTLResourceStorageModeShared];
            if (!buffers[i]) return 0;
        }
        BOOL scale = count == 2;
        if (!scale) {
            buffers[6] = [device newBufferWithLength:w*h*16 options:MTLResourceStorageModePrivate];
            buffers[7] = [device newBufferWithLength:w*h*32 options:MTLResourceStorageModePrivate];
            if (!buffers[6] || !buffers[7]) return 0;
        }
        buffers[8] = [device newBufferWithLength:bytes options:MTLResourceStorageModeShared];
        if (!buffers[8]) return 0;
        for (int pass = scale ? 3 : 0; pass <= (scale ? 3 : 2); ++pass) {
            id<MTLComputePipelineState> pipeline = pipelines[pass];
            if (!pipeline) return 0;
            id<MTLComputeCommandEncoder> encoder = [command computeCommandEncoder];
            if (!encoder) return 0;
            [encoder setComputePipelineState:pipeline];
            for (int i = 0; i < 9; ++i) {
                if (buffers[i]) [encoder setBuffer:buffers[i] offset:0 atIndex:i];
            }
            NSUInteger x = pipeline.threadExecutionWidth;
            NSUInteger y = MIN(8, pipeline.maxTotalThreadsPerThreadgroup / x);
            [encoder dispatchThreads:MTLSizeMake(w, h, 1) threadsPerThreadgroup:MTLSizeMake(x, y, 1)];
            [encoder endEncoding];
        }
        [command commit];
        [command waitUntilCompleted];
        if (command.status != MTLCommandBufferStatusCompleted) return 0;
        memcpy(result, buffers[8].contents, bytes);
        return 1;
    }
}
