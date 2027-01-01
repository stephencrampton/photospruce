#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN
@interface PythonBridge : NSObject
+ (nullable NSString *)process:(NSString *)source
                   destination:(NSString *)destination
                    correction:(NSString *)correction
                       upscale:(BOOL)upscale
                    brightness:(NSInteger)brightness
                       shadows:(NSInteger)shadows
                    highlights:(NSInteger)highlights
                         error:(NSError **)error;
+ (nullable NSString *)scene:(NSString *)source error:(NSError **)error;
@end
NS_ASSUME_NONNULL_END
