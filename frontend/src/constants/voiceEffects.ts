export interface VoiceEffectOption {
  id: string
  label: string
  description: string
}

export interface VoiceEffectsConfig {
  character: VoiceEffectOption[]
  environment: VoiceEffectOption[]
}

export const VOICE_EFFECTS: VoiceEffectsConfig = {
  character: [
    {
      id: 'none',
      label: 'None',
      description: 'No character alteration; baseline dubbed voice.'
    },
    {
      id: "toddler",
      label: "Toddler / Small Child (3-5 yrs)",
      description: "Higher pitch (~1.45x) with lighter low-end and brighter formants for very young children."
    },
    {
      id: 'child',
      label: 'Pre-Teen / Young (10-14 yrs)',
      description: 'Higher pitch with brighter formant shift.'
    },
    {
      id: 'elderly',
      label: 'Older Adult / Elderly',
      description: 'Slightly lower pitch, reduced high frequencies, optional subtle tremor/raspy texture.'
    },
    {
      id: 'deep',
      label: 'Deep / Heavy',
      description: 'Lowered pitch and boosted low-mids for large or intimidating characters.'
    },
    {
      id: 'monster',
      label: 'Monster / Demon / Creature',
      description: 'Deep pitch drop, doubled/layered voice, and slight distortion or ring modulation.'
    },
    {
      id: 'robot',
      label: 'Robot / AI / Sci-Fi',
      description: 'Subtle flanger, vocoder, or metallic delay.'
    },
    {
      id: 'whisper',
      label: 'Whisper',
      description: 'High-pass filter with light compression (or dedicated whisper style if supported by TTS).'
    }
  ],
  environment: [
    {
      id: 'phone',
      label: 'Phone / Radio / Walkie-Talkie',
      description: 'Band-pass filter (~300 Hz to ~3 kHz) with light distortion.'
    },
    {
      id: 'pa_system',
      label: 'TV / Megaphone / PA System',
      description: 'Harsher mid-range band-pass filter with subtle metallic slap-back echo.'
    },
    {
      id: 'reverb_large',
      label: 'Large Room / Hall / Cave',
      description: 'Medium-to-long reverb to match open or echoing spaces.'
    },
    {
      id: 'muffled',
      label: 'Muffled / Behind Wall / Helmet',
      description: 'Low-pass filter to reduce high frequencies and simulate blocked sound.'
    },
    {
      id: 'dream',
      label: 'Dream / Flashback / Inner Monologue',
      description: 'Airy reverb with subtle chorus or slight high-pass filter for a detached feel.'
    },
    {
      id: 'crowd',
      label: 'Crowd / Group / Multiple Voices',
      description:
        'Duplicates the same voice into 4–8 layered copies with slight timing offsets (20–60 ms), subtle pitch/formant variations, stereo panning, and light reverb to sound like multiple people speaking or shouting together.'
    }
  ]
}

export const ALL_VOICE_EFFECTS: VoiceEffectOption[] = [
  ...VOICE_EFFECTS.character,
  ...VOICE_EFFECTS.environment
]

export const VALID_VOICE_EFFECT_IDS = new Set<string>(
  ALL_VOICE_EFFECTS.map((e) => e.id)
)

export function getVoiceEffectDescription(id?: string): string {
  const found = ALL_VOICE_EFFECTS.find((e) => e.id === (id || 'none'))
  return found?.description || ''
}
