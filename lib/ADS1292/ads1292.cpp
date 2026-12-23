#include "ads1292.h"

ads1292::ads1292(uint8_t csPin) {
  _csPin = csPin;
  _spiSettings = SPISettings(100000, MSBFIRST, SPI_MODE1);
}

void ads1292::begin(SPIClass &spiBus) {
  _spi = &spiBus;
  pinMode(_csPin, OUTPUT);
  digitalWrite(_csPin, HIGH);
  
  delay(500); 
  reset();
  
  delayMicroseconds(50); 
  
  sdatac();
  delayMicroseconds(10);
}

void ads1292::reset() {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);           
  _spi->transfer(ADS1292_CMD_RESET);
  delayMicroseconds(10);
  digitalWrite(_csPin, HIGH);          
  _spi->endTransaction(); 
}

void ads1292::wakeup() {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);
  _spi->transfer(ADS1292_CMD_WAKEUP);
  delayMicroseconds(10);
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();
}

void ads1292::standby() {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);
  _spi->transfer(ADS1292_CMD_STANDBY);
  delayMicroseconds(10);
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();
}

void ads1292::start() {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);
  _spi->transfer(ADS_CMD_START);
  delayMicroseconds(10);
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();
}

void ads1292::stop() {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);
  _spi->transfer(ADS_CMD_STOP);
  delayMicroseconds(10);
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();
}

void ads1292::sdatac() {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);
  _spi->transfer(ADS_CMD_SDATAC);
  delayMicroseconds(10);
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();
}

void ads1292::rdatac() {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);
  _spi->transfer(ADS_CMD_RDATAC);
  delayMicroseconds(10);
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();
}

void ads1292::rdata() {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);
  _spi->transfer(ADS_CMD_RDATA);
  delayMicroseconds(10);
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();
}

uint8_t ads1292::readReg(uint8_t reg) {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);
  
  _spi->transfer(ADS_CMD_RREG | (reg & 0x1F));
  _spi->transfer(0x00); // 0x00 means "Read 1 register"
  uint8_t value = _spi->transfer(0x00);
  
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();
  return value;
}

void ads1292::writeReg(uint8_t reg, uint8_t val) {
  _spi->beginTransaction(_spiSettings);
  digitalWrite(_csPin, LOW);
  
  _spi->transfer(ADS_CMD_WREG | (reg & 0x1F));
  _spi->transfer(0x00); // 0x00 means "Write 1 register"
  _spi->transfer(val);
  
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();
}

void ads1292::beginChannel1() {
  writeReg(ADS_REG_CH1SET, 0x00); 
}

void ads1292::beginChannel2() {
  writeReg(ADS_REG_CH2SET, 0x00); 
}

bool ads1292::readECG(uint32_t *status, int32_t *ch1, int32_t *ch2) {
  uint8_t tx[9] = {0}, rx[9] = {0};

  _spi->beginTransaction(SPISettings(4000000, MSBFIRST, SPI_MODE1));
  digitalWrite(_csPin, LOW);
  _spi->transferBytes(tx, rx, 9);
  delayMicroseconds(3);   // chip needs a short pause before CS goes high
  digitalWrite(_csPin, HIGH);
  _spi->endTransaction();

  auto to24 = [&](int i) {
    return ((uint32_t)rx[i] << 16) | ((uint32_t)rx[i + 1] << 8) | rx[i + 2];
  };
  *status = to24(0);
  *ch1 = (int32_t)(to24(3) << 8) >> 8;   // sign-extend 24 bits
  *ch2 = (int32_t)(to24(6) << 8) >> 8;
  return true;
}
