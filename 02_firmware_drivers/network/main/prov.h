/* Wi-Fi setup portal ("provisioning") - no app, no serial cable needed.
 *
 * When does it start?
 *   - no Wi-Fi configured yet (SSID empty or still the "your-wifi" placeholder), or
 *   - the BOOT button (GPIO0) is held for 3 s while the board starts, or
 *   - only if PROV_FALLBACK_PORTAL is 1: the station could not join the saved network for
 *     PROV_FALLBACK_S seconds. Default 0: an open setup Wi-Fi that appears by itself after a
 *     router outage would let anyone nearby re-point the speaker (and OTA-flash it).
 *
 * Then the ESP32 opens its own Wi-Fi "Kestrel-Setup-XXXX" (open, XXXX = end of the MAC).
 * Join it with a phone: a tiny DNS server answers every name with 192.168.4.1, so the
 * phone shows the "sign in to network" page by itself (captive portal). The page lists
 * nearby networks; pick one, type the password and the NUC address, press Save ->
 * settings go to NVS and the board restarts as a normal speaker.
 */
#ifndef PROV_H
#define PROV_H

#define PROV_FALLBACK_S   60        /* saved Wi-Fi not reachable this long -> log / portal */
#ifndef PROV_FALLBACK_PORTAL
#define PROV_FALLBACK_PORTAL 0     /* 1 = open the portal on Wi-Fi loss (old behaviour) */
#endif
#define PROV_BUTTON_GPIO  0         /* DevKit V1 "BOOT" button, active low */
#define PROV_HOLD_MS      3000

int  prov_needed_at_boot(void);     /* 1 = no Wi-Fi configured or BOOT held */
/* AP + DNS + web page. retry_saved = 1 (fallback case): keep trying the saved network every
 * 30 s while nobody is on the setup Wi-Fi, and restart as a speaker once it is back
 * (a router that boots slower than the ESP32 after a power cut must not strand it). */
void prov_start(int retry_saved);
int  prov_active(void);
#endif
