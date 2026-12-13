export type VoiceLanguage = 'en' | 'hi' | 'te'

export type VoiceRecognitionError =
  | 'unsupported'
  | 'permission-denied'
  | 'network'
  | 'no-speech'
  | 'audio-capture'
  | 'aborted'
  | 'unavailable'
  | 'empty'

export type VoiceRecognitionResult = {
  interimText: string
  finalText: string
  isFinal: boolean
}

export type VoiceLabels = {
  startListening: string
  stopListening: string
  listening: string
  playResponse: string
  stopPlayback: string
  replayResponse: string
  privacyNotice: string
  unsupportedRecognition: string
  permissionDenied: string
  recognitionNetwork: string
  recognitionNoSpeech: string
  recognitionUnavailable: string
  recognitionEmpty: string
  unsupportedSynthesis: string
}

export function getVoiceLabels(language: VoiceLanguage): VoiceLabels {
  if (language === 'hi') {
    return {
      startListening: 'बोलकर प्रश्न दें',
      stopListening: 'सुनना बंद करें',
      listening: 'सुन रहे हैं...',
      playResponse: 'उत्तर सुनें',
      stopPlayback: 'बोलना बंद करें',
      replayResponse: 'उत्तर फिर सुनें',
      privacyNotice: 'ब्राउज़र वाणी पहचान ऑडियो को उसके ब्राउज़र सेवा प्रदाता पर संसाधित कर सकती है.',
      unsupportedRecognition: 'इस ब्राउज़र में वाणी पहचान उपलब्ध नहीं है.',
      permissionDenied: 'माइक्रोफ़ोन अनुमति अस्वीकृत हुई.',
      recognitionNetwork: 'वाणी पहचान नेटवर्क त्रुटि के कारण उपलब्ध नहीं हुई.',
      recognitionNoSpeech: 'कोई स्पष्ट वाणी नहीं मिली.',
      recognitionUnavailable: 'वाणी पहचान अभी उपलब्ध नहीं है.',
      recognitionEmpty: 'वाणी से कोई पाठ नहीं मिला.',
      unsupportedSynthesis: 'इस ब्राउज़र में वाणी आउटपुट उपलब्ध नहीं है.',
    }
  }
  if (language === 'te') {
    return {
      startListening: 'మాటలతో ప్రశ్న చెప్పండి',
      stopListening: 'వినడం ఆపండి',
      listening: 'వింటున్నారు...',
      playResponse: 'సమాధానం వినండి',
      stopPlayback: 'చదవడం ఆపండి',
      replayResponse: 'సమాధానం మళ్లీ వినండి',
      privacyNotice: 'బ్రౌజర్ స్పీచ్ గుర్తింపు ఆడియోను బ్రౌజర్ విక్రేత సేవ ద్వారా ప్రాసెస్ చేయవచ్చు.',
      unsupportedRecognition: 'ఈ బ్రౌజర్లో స్పీచ్ గుర్తింపు అందుబాటులో లేదు.',
      permissionDenied: 'మైక్రోఫోన్ అనుమతి తిరస్కరించబడింది.',
      recognitionNetwork: 'నెట్‌వర్క్ లోపం కారణంగా స్పీచ్ గుర్తింపు అందుబాటులో లేదు.',
      recognitionNoSpeech: 'స్పష్టమైన మాటలు వినిపించలేదు.',
      recognitionUnavailable: 'స్పీచ్ గుర్తింపు ప్రస్తుతం అందుబాటులో లేదు.',
      recognitionEmpty: 'మాటల నుండి ఏ పాఠ్యం కూడా అందలేదు.',
      unsupportedSynthesis: 'ఈ బ్రౌజర్లో వాక్ అవుట్‌పుట్ అందుబాటులో లేదు.',
    }
  }
  return {
    startListening: 'Speak a question',
    stopListening: 'Stop listening',
    listening: 'Listening...',
    playResponse: 'Play response',
    stopPlayback: 'Stop playback',
    replayResponse: 'Replay response',
    privacyNotice: 'Browser speech recognition may process audio through the browser vendor’s service.',
    unsupportedRecognition: 'Speech recognition is not available in this browser.',
    permissionDenied: 'Microphone permission was denied.',
    recognitionNetwork: 'Speech recognition was unavailable due to a network error.',
    recognitionNoSpeech: 'No clear speech was detected.',
    recognitionUnavailable: 'Speech recognition is unavailable.',
    recognitionEmpty: 'No text was recognized.',
    unsupportedSynthesis: 'Speech playback is not available in this browser.',
  }
}
