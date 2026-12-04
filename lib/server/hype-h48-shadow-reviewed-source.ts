import {makeH48NativeJournalSource,type H48NativeJournalPin} from "./hype-h48-shadow-journal-source";
import type {H48NativeShadowSource} from "./hype-h48-shadow-observability";

/**
 * Independently reviewed display-only pins. A new reviewed source commit is
 * required to populate this list. Never copy the legacy runtime SHA, request
 * parameters, environment variables, or an unverified release marker here.
 * This is not the certificate/quantity/DD registry and grants no authority.
 */
const REVIEWED_NATIVE_DISPLAY_PINS:readonly H48NativeJournalPin[]=Object.freeze([]);

export function selectH48ReviewedDisplaySource(
  pins:readonly H48NativeJournalPin[],
  factory:(pin:H48NativeJournalPin)=>H48NativeShadowSource=makeH48NativeJournalSource,
):H48NativeShadowSource|undefined{
  // Multiple pins are ambiguous, even if they identify the same SHA.
  if(!Array.isArray(pins)||pins.length!==1)return undefined;
  const pin=pins[0];
  try{
    if(!pin||!(/^[a-f0-9]{40}$/).test(pin.expectedSha)||
      pin.serviceUnit!=="disdex-h48-native-shadow@"+pin.expectedSha+".service"||
      pin.releaseRoot!=="/home/deploy/disdex-trading/releases/"+pin.expectedSha||
      !Number.isSafeInteger(pin.maxAgeMs)||pin.maxAgeMs<=0)return undefined;
    return factory(Object.freeze({...pin}));
  }catch{return undefined;}
}

export function loadReviewedH48NativeDisplaySource():H48NativeShadowSource|undefined{
  return selectH48ReviewedDisplaySource(REVIEWED_NATIVE_DISPLAY_PINS);
}