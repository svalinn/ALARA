/* $Id: ADJLib.h,v 1.11 2003-06-10 20:23:11 wilsonp Exp $ */
#include "alara.h"

/** \brief Support for "adjoint" library format for reverse calculations

This class provides access to data libraries which follow the ALARA v1
binary merged library format.  This class is derived directly and
publicly from class DataLib.

*** Supported Data Library Formats ***

This catalogue of data library types should be included in every new
module developed to support a new data library format.

                       Input
Identifier     Value   String   Description
-------------------------------------------------------------------
DATALIB_NULL     0     null     A basic DataLib object
                                (should rarely be used in final object)
DATALIB_ALARA    1     alara    The default ALARA v1 binary format.
DATALIB_ASCII    2     ascii    A basic ASCII DataLib object
                                (should rarely be used in final object)
DATALIB_EAF      3     eaf      A data library following the formatting
                                definition of the EAF library (roughly
                                ENDF/B-6) 
DATALIB_ADJOINT  4     adj      An alara binary library in reversed format
                                for reverse calculations.
DATALIB_GAMMA    5     gamma    An alara binary library containing gamma
                                source information.
DATALIB_IEAF     6     ieaf     A data library with cross-section
                                libraries following the GENDF format and 
                                decay/gamma libraries following the 
                                formatting definition of the EAF library 
                                (roughly ENDF/B-6)
                                (roughly ENDF/B-6)
DATALIB_FEIND    7     feind    A FEIND library
DATALIB_ALARAJOY 8     ajoy     A hybrid data library following the formatting
                                definition of the FENDL 3.2b (TENDL 2017)
                                library (TENDL and PENDF format, converted
                                to GENDF format by an NJOY wrapped Python 
                                preprocessor) for transmutation and the EAF
                                library for decay.        
-------------------------------------------------------------------


*/

#ifndef ADJLIB_H
#define ADJLIB_H

#include "ALARALib.h"


#include <map>
#include <vector>

class ADJLib : public ALARALib
{
protected:
  /// The reactions that produce one daughter isotope: the isotope ID
  /// of each parent, mapped to the binary library offset of that
  /// reaction in the forward library.  Only the first reaction found
  /// for each parent is kept.
  typedef std::map<int,long> ParentRxns;

  /// Every daughter isotope in the forward library, mapped to the
  /// reactions that produce it.  Both levels are ordered by isotope ID.
  std::map<int,ParentRxns> daugList;

  /// Standard C file pointer to binary library
  FILE* normBinLib;

  /// Total production cross-section from all reactions
  std::vector<float> totalXSection;

  /// Average decay energies for alpha, beta, & gamma
  float E[3];

  /// Half-life in seconds
  float thalf;

  /// Cross-section data
  std::vector<float> xSection;

  /// String representation of particles emitted from reaction
  char emitted[32];

  /// copy the header information from the forward binary library 
  void copyHead();

  ///
  void getForwardData(int);

  /// Write the entry for one daughter isotope and its reactions
  void writeData(int, const ParentRxns&);

  ///
  void build();
  
public:
  ADJLib(char*,int setType=DATALIB_ADJOINT);
  ADJLib(char*,char*);

  
};

#endif


