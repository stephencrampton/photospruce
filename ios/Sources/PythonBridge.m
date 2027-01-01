#import <Python.h>
#import "../PythonBridge.h"

// One isolated interpreter per process. Only trusted code in the signed app is imported.
static NSString *initializeRuntime(void) {
    NSBundle *bundle = NSBundle.mainBundle;
    NSString *home = [bundle.resourcePath stringByAppendingPathComponent:@"python"];
    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.write_bytecode = 0;
    config.install_signal_handlers = 0;
    PyStatus status = PyConfig_SetBytesString(&config, &config.home, home.fileSystemRepresentation);
    if (!PyStatus_Exception(status)) {
        status = PyConfig_SetBytesString(&config, &config.executable,
                                         bundle.executablePath.fileSystemRepresentation);
    }
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {
        return status.err_msg ? @(status.err_msg) : @"The photo engine could not start.";
    }
    PyEval_SaveThread();
    return nil;
}

static NSString *callPython(PyObject *(^invoke)(PyObject *), NSError **error) {
    static dispatch_once_t once;
    static NSString *startupError;
    dispatch_once(&once, ^{ startupError = initializeRuntime(); });
    NSString *failure = startupError;
    NSString *report = nil;
    if (!failure) {
        PyGILState_STATE state = PyGILState_Ensure();
        PyObject *module = PyImport_ImportModule("photospruce.presentation.mobile");
        PyObject *result = module ? invoke(module) : NULL;
        const char *value = result ? PyUnicode_AsUTF8(result) : NULL;
        if (value) {
            report = [NSString stringWithUTF8String:value];
        } else {
            PyObject *exception = PyErr_GetRaisedException();
            PyObject *text = exception ? PyObject_Str(exception) : NULL;
            const char *message = text ? PyUnicode_AsUTF8(text) : NULL;
            failure = message ? @(message) : @"The photo engine could not process this image.";
            Py_XDECREF(text);
            Py_XDECREF(exception);
            PyErr_Clear();
        }
        Py_XDECREF(result);
        Py_XDECREF(module);
        PyGILState_Release(state);
    }
    if (failure && error) {
        *error = [NSError errorWithDomain:@"PhotoSpruce" code:1
                                 userInfo:@{NSLocalizedDescriptionKey: failure}];
    }
    return report;
}

@implementation PythonBridge
+ (NSString *)process:(NSString *)source destination:(NSString *)destination
           correction:(NSString *)correction upscale:(BOOL)upscale
           brightness:(NSInteger)brightness shadows:(NSInteger)shadows
           highlights:(NSInteger)highlights error:(NSError **)error {
    return callPython(^PyObject *(PyObject *module) {
        return PyObject_CallMethod(module, "process", "sssiiii",
            source.UTF8String, destination.UTF8String, correction.UTF8String, (int)upscale,
            (int)brightness, (int)shadows, (int)highlights);
    }, error);
}

+ (NSString *)scene:(NSString *)source error:(NSError **)error {
    return callPython(^PyObject *(PyObject *module) {
        return PyObject_CallMethod(module, "describe_scene", "s", source.UTF8String);
    }, error);
}
@end
