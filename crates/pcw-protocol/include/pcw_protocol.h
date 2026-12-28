/* PCWEngine C ABI — pcw-protocol (pcw/1).
 *
 * Strings returned by pcw_request / pcw_drain_events / pcw_last_error / pcw_protocol_name
 * are UTF-8 JSON (protocol_name is a static literal "pcw/1"). Free heap strings with pcw_string_free.
 * The ABI is a thin wrapper over the same versioned JSON protocol as stdio IPC.
 *
 * Example:
 *   void* h = pcw_create(scenario_json);          // or NULL for hello-only session
 *   char* r = pcw_request(h, "{\"protocol\":\"pcw/1\",\"id\":1,\"source\":\"ai:test\",\"payload\":{\"op\":\"hello\"}}");
 *   puts(r); pcw_string_free(r);
 *   char* ev = pcw_drain_events(h); puts(ev); pcw_string_free(ev);
 *   pcw_destroy(h);
 */
#ifndef PCW_PROTOCOL_H
#define PCW_PROTOCOL_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

uint32_t pcw_protocol_version(void);
const char* pcw_protocol_name(void);
void* pcw_create(const char* scenario_json);
void pcw_destroy(void* handle);
char* pcw_request(void* handle, const char* request_json);
char* pcw_drain_events(void* handle);
char* pcw_last_error(void* handle);
void pcw_string_free(char* s);

#ifdef __cplusplus
}
#endif

#endif /* PCW_PROTOCOL_H */