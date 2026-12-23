#include <Arduino.h>
#include <ads1292.h>
#include "ESP32Port.h"

extern "C"
{
#include "ad5940.h"
#include "AD5940.h"
#include "AD5940Main.h"
#include "BodyImpedance-HiZ_Electrodes.h"
}

#define RUN_BIA 1

#define FSPI_CLK 12
#define FSPI_MISO 13
#define FSPI_MOSI 11

// ADS1292
#define ADS1292_CS_PIN 6
#define ADS1292_DRDY_PIN 5
static const float adsGain = 6.0f;   // matches CH2SET = 0x00
static const float ADS_VREF = 2.42f; // internal reference

// AD5940
#define AD5940_CS_PIN 10
#define AD5940_INT_PIN 8
#define APPBUFF_SIZE 512

static inline float countsToMicrovolts(int32_t counts)
{
  return counts * (2.0f * ADS_VREF / (adsGain * 16777216.0f)) * 1e6f;
}

// 20-450 Hz 4th order Butterworth bandpass + 60 Hz notch, for 2000 SPS
struct Biquad
{
  float b0, b1, b2, a1, a2, z1, z2;
};
static Biquad filters[] = {
    {0.05851270857f, 0.1170254171f, 0.05851270857f, -0.2322944548f, 0.05846329028f},
    {1.0f, 2.0f, 1.0f, -0.2448909812f, 0.4773969315f},
    {1.0f, -2.0f, 1.0f, -1.880583303f, 0.8848214006f},
    {1.0f, -2.0f, 1.0f, -1.951600194f, 0.9555335061f},
    {0.9968682358f, -1.958421917f, 0.9968682358f, -1.958421917f, 0.9937364715f},
};

static float filterSample(float x)
{
  for (Biquad &f : filters)
  {
    float out = f.b0 * x + f.z1;
    f.z1 = f.b1 * x - f.a1 * out + f.z2;
    f.z2 = f.b2 * x - f.a2 * out;
    x = out;
  }
  return x;
}

uint32_t AppBuff[APPBUFF_SIZE];
SPIClass SharedSPI(FSPI);
ads1292 sEMG(ADS1292_CS_PIN);

volatile uint32_t sEMGPending = 0;
uint32_t samples = 0, missed = 0, bad = 0;

void IRAM_ATTR sEMGDataReadyISR()
{
  sEMGPending = sEMGPending + 1;
}

void setup()
{
  Serial.begin(921600);
  delay(3000);

  SharedSPI.begin(FSPI_CLK, FSPI_MISO, FSPI_MOSI, -1);
  pinMode(AD5940_CS_PIN, OUTPUT);
  digitalWrite(AD5940_CS_PIN, HIGH);

  Serial.println("Initializing ADS1292...");
  sEMG.begin(SharedSPI);
  Serial.printf("ADS1292 Chip ID: 0x%02X\n", sEMG.readReg(ADS_REG_ID));

  Serial.println("Initializing AD5940...");

  AD5940(SharedSPI, AD5940_CS_PIN, AD5940_INT_PIN);
  AD5940PlatformCfg();
  AD5940BIAStructInit();

  AD5940Err initErr = AppBIAInit(AppBuff, APPBUFF_SIZE);

  Serial.printf("AppBIAInit result: %d\n", initErr);

  #if RUN_BIA
    AD5940Err startErr = AppBIACtrl(BIACTRL_START, 0);
    Serial.printf("AppBIACtrl result: %d\n", startErr);
  #endif

  sEMG.sdatac();
  delayMicroseconds(20);
  sEMG.writeReg(ADS_REG_CONFIG2, 0xA0);
  sEMG.writeReg(ADS_REG_CONFIG1, 0x04); // 2000 SPS
  sEMG.writeReg(ADS_REG_CH1SET, 0x01);  // channel 1: shorted
  sEMG.writeReg(ADS_REG_CH2SET, 0x00);  // channel 2: electrodes, gain 6
  sEMG.writeReg(ADS_REG_RLD_SENS, 0x2C);
  delay(100);

  Serial.printf("CONFIG1: %02X  CH2SET: %02X  RLD: %02X  RUN_BIA: %d\n",
                sEMG.readReg(ADS_REG_CONFIG1), sEMG.readReg(ADS_REG_CH2SET),
                sEMG.readReg(ADS_REG_RLD_SENS), RUN_BIA);

  pinMode(ADS1292_DRDY_PIN, INPUT);
  attachInterrupt(digitalPinToInterrupt(ADS1292_DRDY_PIN), sEMGDataReadyISR, FALLING);

  sEMG.start();
  delay(1);
  sEMG.rdatac();
}

void loop()
{
#if RUN_BIA
  // Z,time_ms,ohms
  if (AD5940_GetMCUIntFlag())
{
    AD5940_ClrMCUIntFlag();

    uint32_t count = APPBUFF_SIZE;
    AppBIAISR(AppBuff, &count);

    fImpCar_Type *imp = (fImpCar_Type *)AppBuff;

    Serial.printf("DataCount: %lu\n", (unsigned long)count);

    for (uint32_t i = 0; i < count; i++)
    {
        float real = imp[i].Real;
        float imag = imp[i].Image;

        float magnitude = sqrtf(real * real + imag * imag);

        const char *labels[] = {
            "E1", "E2", "E3", "E4", "ZB"
        };

        Serial.printf(
            "%s,%lu,Real: %.3f,Imag: %.3f,Mag: %.3f\n",
            labels[i % 5],
            millis(),
            real,
            imag,
            magnitude
        );
    }
}
#endif

  if (!sEMGPending)
    return;

  noInterrupts();
  uint32_t pending = sEMGPending;
  sEMGPending = 0;
  interrupts();
  missed += pending - 1;

  uint32_t status;
  int32_t ch1, ch2;
  sEMG.readECG(&status, &ch1, &ch2);
  if ((status & 0xF00000) != 0xC00000)
  {
    bad++;
    return;
  }

  float raw_uV = countsToMicrovolts(ch2);
  float normalized = filterSample(raw_uV) / 1000.0f / 0.002f; // mV, then training scale

  // sEMG data
  // E,time_ms,normalized
  //Serial.printf("E,%lu,%.3f\n", millis(), normalized);

  // sEMG sample status
  // S,time_ms,samples,missed,bad,raw_uV   (about once a second)
  // if (++samples % 2000 == 0)
  //   Serial.printf("S,%lu,%lu,%lu,%lu,%.1f\n", millis(), (unsigned long)samples,
  //                 (unsigned long)missed, (unsigned long)bad, raw_uV);
}