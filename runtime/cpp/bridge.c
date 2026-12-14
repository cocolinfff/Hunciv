//
// 游戏线程 ↔ ArkTS 主线程的同步桥。
//
// 为什么需要它：DocumentViewPicker 只能在 ArkTS 侧调，而调它的是 JVM 里的游戏线程。
// 两边既不同线程也不同运行时，唯一安全的通道是 napi_threadsafe_function —— 它把
// 调用投递到 ArkTS 的事件循环上执行。游戏线程在条件变量上等结果。
//
// 为什么可以只留一个待决槽： picker 是模态的，游戏线程在等的时候不会再发第二个请求。
// 多槽位只会带来「哪个结果配哪个请求」的问题，而这里根本不存在并发。
//

#include <napi/native_api.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "globals.h"

#define BRIDGE_PICK_READ     1
#define BRIDGE_PICK_SAVE     2
#define BRIDGE_COMMIT_SAVE   3
#define BRIDGE_SCREEN_BOUNDS 4

#define BRIDGE_NAME_CAP 256
#define BRIDGE_MIME_CAP 128
#define BRIDGE_LOC_CAP  512

typedef struct {
    int      kind;
    uint32_t id;
    char     name[BRIDGE_NAME_CAP];
    char     mime[BRIDGE_MIME_CAP];
    /* COMMIT_SAVE 的载荷。请求结构体自己拥有它，resolve 之后释放。 */
    unsigned char *data;
    size_t   data_len;
} BridgeRequest;

typedef struct {
    int    ok;
    char   location[BRIDGE_LOC_CAP];
    unsigned char *data;
    size_t data_len;
    int    bounds[2];
} BridgeResult;

static napi_threadsafe_function g_tsfn;
static pthread_mutex_t g_mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t  g_cond  = PTHREAD_COND_INITIALIZER;
static BridgeRequest  *g_pending;      /* 非 NULL = 有请求在飞 */
static BridgeResult    g_result;
static int             g_resolved;
static uint32_t        g_next_id = 1;

/* ---------------------------------------------------------------- ArkTS 侧 */

/* 投递到 ArkTS 线程上执行：把请求结构体翻成一个普通对象交给回调。 */
static void call_js(napi_env env, napi_value js_callback, void *context, void *data)
{
    (void)context;
    BridgeRequest *req = data;
    if (env == NULL || js_callback == NULL) {
        /* 运行时正在销毁。不能把游戏线程永远晾在条件变量上，也不能留下悬空的待决槽。 */
        pthread_mutex_lock(&g_mutex);
        if (g_pending == req) {
            memset(&g_result, 0, sizeof(g_result));
            g_pending = NULL;
            g_resolved = 1;
            pthread_cond_signal(&g_cond);
        }
        pthread_mutex_unlock(&g_mutex);
        free(req->data);
        free(req);
        return;
    }

    napi_value obj, kind, id, name, mime;
    napi_create_object(env, &obj);
    napi_create_int32(env, req->kind, &kind);
    napi_set_named_property(env, obj, "kind", kind);
    napi_create_uint32(env, req->id, &id);
    napi_set_named_property(env, obj, "id", id);
    napi_create_string_utf8(env, req->name, NAPI_AUTO_LENGTH, &name);
    napi_set_named_property(env, obj, "name", name);
    napi_create_string_utf8(env, req->mime, NAPI_AUTO_LENGTH, &mime);
    napi_set_named_property(env, obj, "mime", mime);

    napi_value payload;
    if (req->data != NULL && req->data_len > 0) {
        void *dst = NULL;
        if (napi_create_arraybuffer(env, req->data_len, &dst, &payload) == napi_ok)
            memcpy(dst, req->data, req->data_len);
        else
            napi_get_null(env, &payload);
    } else {
        napi_get_null(env, &payload);
    }
    napi_set_named_property(env, obj, "data", payload);

    napi_value undefined, argv[1] = { obj };
    napi_get_undefined(env, &undefined);
    napi_call_function(env, undefined, js_callback, 1, argv, NULL);

    /* 载荷已经拷进 ArrayBuffer，请求侧的副本到此为止。结构体本身留到 resolve_bridge
     * 校验完 id 再释放，所以这里只清载荷 —— 那边 free(NULL) 是安全的。 */
    free(req->data);
    req->data = NULL;
    req->data_len = 0;
}

/* ArkTS: main.registerBridge(callback) */
napi_value register_bridge(napi_env env, napi_callback_info info)
{
    size_t argc = 1;
    napi_value argv[1];
    napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
    napi_valuetype t;
    if (argc < 1 || napi_typeof(env, argv[0], &t) != napi_ok || t != napi_function) {
        napi_throw_type_error(env, NULL, "registerBridge expects a function");
        return NULL;
    }
    if (g_tsfn != NULL) {
        napi_throw_error(env, NULL, "bridge already registered");
        return NULL;
    }

    napi_value resource_name;
    napi_create_string_utf8(env, "UncivBridge", NAPI_AUTO_LENGTH, &resource_name);
    napi_threadsafe_function created = NULL;
    napi_status st = napi_create_threadsafe_function(env, argv[0], NULL, resource_name,
                                                     0, 1, NULL, NULL, NULL, call_js, &created);
    if (st != napi_ok) {
        napi_throw_error(env, NULL, "napi_create_threadsafe_function failed");
        return NULL;
    }
    /* 游戏线程是唯一的调用方，但它不是创建这个 tsfn 的线程。 */
    napi_unref_threadsafe_function(env, created);

    /* 发布在锁里：游戏线程可能在 registerBridge 返回之前就已经在等桥了。 */
    pthread_mutex_lock(&g_mutex);
    g_tsfn = created;
    pthread_mutex_unlock(&g_mutex);

    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

/* ArkTS: main.resolveBridge(id, ok, location, data)
 * data 是 ArrayBuffer 或 null。location 是给人看的路径，不是 URI。 */
napi_value resolve_bridge(napi_env env, napi_callback_info info)
{
    size_t argc = 4;
    napi_value argv[4];
    napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
    if (argc < 2) {
        napi_throw_type_error(env, NULL, "resolveBridge(id, ok, location?, data?)");
        return NULL;
    }

    uint32_t id = 0;
    napi_get_value_uint32(env, argv[0], &id);
    bool ok = false;
    napi_get_value_bool(env, argv[1], &ok);

    pthread_mutex_lock(&g_mutex);
    if (g_pending == NULL || g_pending->id != id) {
        /* 迟到的结果（玩家取消了上一个又开了下一个）不能写进当前槽。 */
        pthread_mutex_unlock(&g_mutex);
        napi_value undefined;
        napi_get_undefined(env, &undefined);
        return undefined;
    }

    memset(&g_result, 0, sizeof(g_result));
    g_result.ok = ok ? 1 : 0;

    if (argc >= 3) {
        napi_valuetype t;
        if (napi_typeof(env, argv[2], &t) == napi_ok && t == napi_string) {
            size_t written = 0;
            napi_get_value_string_utf8(env, argv[2], g_result.location, BRIDGE_LOC_CAP, &written);
        }
    }

    if (argc >= 4) {
        bool is_ab = false;
        napi_is_arraybuffer(env, argv[3], &is_ab);
        if (is_ab) {
            void *src = NULL;
            size_t len = 0;
            if (napi_get_arraybuffer_info(env, argv[3], &src, &len) == napi_ok && len > 0) {
                g_result.data = malloc(len);
                if (g_result.data != NULL) {
                    memcpy(g_result.data, src, len);
                    g_result.data_len = len;
                }
            }
        } else {
            /* SCREEN_BOUNDS 用普通数组回 [w, h]。 */
            bool is_arr = false;
            napi_is_array(env, argv[3], &is_arr);
            if (is_arr) {
                for (int i = 0; i < 2; i++) {
                    napi_value item;
                    if (napi_get_element(env, argv[3], i, &item) == napi_ok)
                        napi_get_value_int32(env, item, &g_result.bounds[i]);
                }
            }
        }
    }

    free(g_pending->data);
    free(g_pending);
    g_pending = NULL;
    g_resolved = 1;
    pthread_cond_signal(&g_cond);
    pthread_mutex_unlock(&g_mutex);

    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

/* ---------------------------------------------------------------- 游戏线程侧 */

/* 发一个请求并等它回来。返回时 g_result 有效，调用方负责释放 g_result.data。
 * 没有注册桥（ ArkTS 还没起来 / 已经销毁）时返回 0，调用方各自表达失败。 */
static int transact(BridgeRequest *req)
{
    pthread_mutex_lock(&g_mutex);
    napi_threadsafe_function tsfn = g_tsfn;
    if (tsfn == NULL || g_pending != NULL) {
        /* 没注册桥，或模态假设被打破 —— 宁可拒绝也不覆盖在飞的那个。 */
        pthread_mutex_unlock(&g_mutex);
        if (tsfn != NULL) SDL_Log(" !! bridge: a request is already in flight");
        free(req->data);
        free(req);
        return 0;
    }
    req->id = g_next_id++;
    g_pending = req;
    g_resolved = 0;
    pthread_mutex_unlock(&g_mutex);

    if (napi_call_threadsafe_function(tsfn, req, napi_tsfn_blocking) != napi_ok) {
        pthread_mutex_lock(&g_mutex);
        if (g_pending == req) g_pending = NULL;
        pthread_mutex_unlock(&g_mutex);
        free(req->data);
        free(req);
        return 0;
    }

    pthread_mutex_lock(&g_mutex);
    while (!g_resolved)
        pthread_cond_wait(&g_cond, &g_mutex);
    pthread_mutex_unlock(&g_mutex);
    return 1;
}

static BridgeRequest *new_request(int kind)
{
    BridgeRequest *req = calloc(1, sizeof(*req));
    if (req != NULL) req->kind = kind;
    return req;
}

static void copy_jstring(JNIEnv *env, jstring src, char *dst, size_t cap)
{
    dst[0] = '\0';
    if (src == NULL) return;
    const char *utf = (*env)->GetStringUTFChars(env, src, NULL);
    if (utf == NULL) return;
    SDL_strlcpy(dst, utf, cap);
    (*env)->ReleaseStringUTFChars(env, src, utf);
}

JNIEXPORT jobject JNICALL
Java_com_unciv_app_harmonyos_HarmonyBridge_pickAndRead(JNIEnv *env, jclass cls)
{
    (void)cls;
    BridgeRequest *req = new_request(BRIDGE_PICK_READ);
    if (req == NULL || !transact(req)) return NULL;

    jobject result = NULL;
    if (g_result.ok && g_result.data != NULL) {
        jbyteArray bytes = (*env)->NewByteArray(env, (jsize)g_result.data_len);
        if (bytes != NULL) {
            (*env)->SetByteArrayRegion(env, bytes, 0, (jsize)g_result.data_len,
                                       (const jbyte *)g_result.data);
            jstring location = (*env)->NewStringUTF(env, g_result.location);
            jclass picked = (*env)->FindClass(env, "com/unciv/app/harmonyos/HarmonyBridge$PickedFile");
            if (picked != NULL) {
                jmethodID ctor = (*env)->GetMethodID(env, picked, "<init>", "(Ljava/lang/String;[B)V");
                if (ctor != NULL)
                    result = (*env)->NewObject(env, picked, ctor, location, bytes);
            }
        }
    }
    free(g_result.data);
    g_result.data = NULL;
    return result;
}

JNIEXPORT jstring JNICALL
Java_com_unciv_app_harmonyos_HarmonyBridge_pickSaveTarget(JNIEnv *env, jclass cls,
                                                          jstring suggestedName, jstring mimeType)
{
    (void)cls;
    BridgeRequest *req = new_request(BRIDGE_PICK_SAVE);
    if (req == NULL) return NULL;
    copy_jstring(env, suggestedName, req->name, BRIDGE_NAME_CAP);
    copy_jstring(env, mimeType, req->mime, BRIDGE_MIME_CAP);
    if (!transact(req)) return NULL;

    jstring result = NULL;
    if (g_result.ok)
        result = (*env)->NewStringUTF(env, g_result.location);
    free(g_result.data);
    g_result.data = NULL;
    return result;
}

JNIEXPORT jboolean JNICALL
Java_com_unciv_app_harmonyos_HarmonyBridge_commitSave(JNIEnv *env, jclass cls, jbyteArray data)
{
    (void)cls;
    BridgeRequest *req = new_request(BRIDGE_COMMIT_SAVE);
    if (req == NULL) return JNI_FALSE;
    if (data != NULL) {
        jsize len = (*env)->GetArrayLength(env, data);
        if (len > 0) {
            req->data = malloc((size_t)len);
            if (req->data != NULL) {
                (*env)->GetByteArrayRegion(env, data, 0, len, (jbyte *)req->data);
                req->data_len = (size_t)len;
            }
        }
    }
    if (!transact(req)) return JNI_FALSE;
    jboolean ok = g_result.ok ? JNI_TRUE : JNI_FALSE;
    free(g_result.data);
    g_result.data = NULL;
    return ok;
}

JNIEXPORT jintArray JNICALL
Java_com_unciv_app_harmonyos_HarmonyBridge_getScreenBounds(JNIEnv *env, jclass cls)
{
    (void)cls;
    jintArray result = (*env)->NewIntArray(env, 2);
    if (result == NULL) return NULL;
    jint bounds[2] = { 0, 0 };

    BridgeRequest *req = new_request(BRIDGE_SCREEN_BOUNDS);
    if (req != NULL && transact(req)) {
        bounds[0] = g_result.bounds[0];
        bounds[1] = g_result.bounds[1];
        free(g_result.data);
        g_result.data = NULL;
    }
    (*env)->SetIntArrayRegion(env, result, 0, 2, bounds);
    return result;
}