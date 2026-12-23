/* $Id: ADJLib.C,v 1.10 2003-12-01 20:25:52 wilsonp Exp $ */
#include "ADJLib.h"

/* open an existing library */
ADJLib::ADJLib(char* fname,int setType) :
  ALARALib(fname,setType), thalf(0)
{ 
  E[0] = 0;
  E[1] = 0;
  E[2] = 0;
  thalf = 0;

}
  
/* create a new library */
ADJLib::ADJLib(char* fname, char* adjLibName) :
  ALARALib(fname,DATALIB_ALARA)
{
  normBinLib = binLib;

  char adjointLibName[256], adjointIdxName[256];
  strcpy(adjointLibName,adjLibName);
  strcat(adjointLibName,".lib");
  strcpy(adjointIdxName,adjLibName);
  strcat(adjointIdxName,".idx");

  binLib = fopen(adjointLibName,"wb");
  tmpIdx.open(adjointIdxName, ios::out);

  offset = 0;

  totalXSection.resize(nGroups+1);
  E[0] = 0;
  E[1] = 0;
  E[2] = 0;
  thalf = 0;
  xSection.resize(nGroups+1);

  if (normBinLib != NULL)
    build();

  close(nParents,DATALIB_ADJOINT,adjointIdxName);
  fclose(normBinLib);

}

void ADJLib::copyHead()
{
  /* flags in the library that say whether group boundaries and group
     weights follow (ALARALib::writeHead() writes them as SINT) */
  int hasGrpBnds, hasGrpWeights;

  /* initialize these values for new library */
  offset = 0;
  nParents = daugList.size();

  /* save place for offset of index */
  offset += fwrite(&offset,SLONG,1,binLib)*SLONG;

  /* save place for number of parents: an 8-byte slot, of which
     close() fills in the first SINT bytes */
  long nParentsSlot = 0;
  offset += fwrite(&nParentsSlot,SLONG,1,binLib)*SLONG;

  /* write number of neutron groups */
  offset += fwrite(&nGroups,SINT,1,binLib)*SINT;

  /* read grpBound info */
  /* make sure we are at the correct place in the normal library */
  fseek(normBinLib,offset,SEEK_SET);

  /* read and write grpBnds flag */
  fread(&hasGrpBnds,SINT,1,normBinLib);
  tmpIdx << -1 << "\t" << offset << endl;
  offset += fwrite(&hasGrpBnds,SINT,1,binLib)*SINT;
  /* read and write grpBnds data */
  if (hasGrpBnds != 0)
    {
      std::vector<float> grpBnds(nGroups+1);
      fread(grpBnds.data(),SFLOAT,nGroups+1,normBinLib);
      offset += fwrite(grpBnds.data(),SFLOAT,nGroups+1,binLib)*SFLOAT;
    }

  /* read and write grpWeights flag */
  fread(&hasGrpWeights,SINT,1,normBinLib);
  tmpIdx << 0 << "\t" << offset << endl;
  offset += fwrite(&hasGrpWeights,SINT,1,binLib)*SINT;
  /* read and write grpWeights data */
  if (hasGrpWeights != 0)
    {
      std::vector<float> grpWeights(nGroups);
      fread(grpWeights.data(),SFLOAT,nGroups,normBinLib);
      offset += fwrite(grpWeights.data(),SFLOAT,nGroups,binLib)*SFLOAT;
    }

  debug(4,"Copied header info.");
}

void ADJLib::getForwardData(int kza)
{
  int nRxns, checkKza, rxnNum, gNum, emittedLen;
  int numNZGroups;
  long normOffset = idx->search(kza);
  float extraGroup;
  
  /* initialize data */
  for (gNum=0;gNum<=nGroups;gNum++)
    totalXSection[gNum] = 0;
  E[0] = 0;
  E[1] = 0;
  E[2] = 0;
  thalf = 0;

  if (normOffset > 0)
    {
      fseek(normBinLib,normOffset,SEEK_SET);
      verbose(5,"Found data for %d at offset %d",kza,normOffset);

      /* get isotope info */
      fread(&checkKza,SINT,1,normBinLib);
      fread(&nRxns,SINT,1,normBinLib);
      fread(&thalf,SFLOAT,1,normBinLib);
      fread(E,SFLOAT,3,normBinLib);

      if (thalf>0)
	totalXSection[nGroups] = log(2)/thalf;

      /* Read info for each daughter */
      for (rxnNum=0;rxnNum<nRxns;rxnNum++)
	{
	  fread(&checkKza,SINT,1,normBinLib);
	  fread(&emittedLen,SINT,1,normBinLib);
	  fread(emitted,1,emittedLen,normBinLib);
	  emitted[emittedLen] = '\0';
	  fread(&numNZGroups,1,SINT,normBinLib);
	  fread(xSection.data(),SFLOAT,numNZGroups,normBinLib);
	  if (strcmp(emitted,"x"))
	    for (gNum=0;gNum<numNZGroups;gNum++)
	      totalXSection[gNum] += xSection[gNum];
	  fread(&extraGroup,SFLOAT,1,normBinLib);
	}
    }

}      


void ADJLib::writeData(int kza, const ParentRxns& parents)
{
  int parKza, nRxns;
  long normOffset;

  int checkKza,emittedLen;
  int numNZGroups;

  float extraGroup;

  nRxns = parents.size();

  verbose(2,"Writing entry for %d (%d)",kza,offset);

  /* member offset is used in ALARALib::readData(...) */
  getForwardData(kza);

  /* write parent isotope info */
  tmpIdx << kza << "\t" << nRxns << "\t" << thalf <<"\t" << offset << endl;
  offset += fwrite(&kza,SINT,1,binLib)*SINT;
  offset += fwrite(&nRxns,SINT,1,binLib)*SINT;
  offset += fwrite(&thalf,SFLOAT,1,binLib)*SFLOAT;
  offset += fwrite(E,SFLOAT,3,binLib)*SFLOAT;
  offset += fwrite(totalXSection.data(),SFLOAT,nGroups+1,binLib)*SFLOAT;

  for (ParentRxns::const_iterator rxn = parents.begin();
       rxn != parents.end(); ++rxn)
    {
      parKza = rxn->first;
      normOffset = rxn->second;

      fseek(normBinLib,normOffset,SEEK_SET);
      
      fread(&checkKza,SINT,1,normBinLib);
      fread(&emittedLen,SINT,1,normBinLib);
      fread(emitted,1,emittedLen,normBinLib);
      emitted[emittedLen] = '\0';
      fread(&numNZGroups,SINT,1,normBinLib);
      fread(xSection.data(),SFLOAT,numNZGroups,normBinLib);
      fread(&extraGroup,SFLOAT,1,normBinLib);

      tmpIdx << "\t" << parKza << "\t" << emitted 
	     << "\t" << offset << endl;
      
      offset+=fwrite(&parKza,SINT,1,binLib)*SINT;
      offset+=fwrite(&emittedLen,SINT,1,binLib)*SINT;
      offset+=fwrite(emitted,1,emittedLen,binLib);
      offset+=fwrite(&numNZGroups,SINT,1,binLib)*SINT;
      offset+=fwrite(xSection.data(),SFLOAT,numNZGroups,binLib)*SFLOAT;
      offset+=fwrite(&extraGroup,SFLOAT,1,binLib)*SFLOAT;

    }
}
  

void ADJLib::build()
{
  int libType;
  int parNum, parKza, daugKza,emittedLen;
  int junkInt, nRxns, rxnNum;
  long junkLong, idxOffset, rxnOffset;
  
  /* make sure we are at the top of the library */
  fseek(normBinLib,0L,SEEK_SET);
  
  /* find index */
  fread(&idxOffset,SLONG,1,normBinLib);
  fseek(normBinLib,idxOffset,SEEK_SET);
  
  debug(0,"Skipped to index offset: %d",idxOffset);
  /* read number of parents and number of groups */
  fread(&libType,SINT,1,normBinLib);
  debug(0,"Library type: %c",libType);
  fread(&nParents,SINT,1,normBinLib);
  debug(0,"Number of parents: %d",nParents);
  fread(&nGroups,SINT,1,normBinLib);
  totalXSection.resize(nGroups+1);
  xSection.resize(nGroups+1);
  
  fread(&junkInt,SINT,1,normBinLib);
  fread(&junkLong,SLONG,1,normBinLib);
  fread(&junkInt,SINT,1,normBinLib);
  fread(&junkLong,SLONG,1,normBinLib);
  
  if (nParents>0)
    {
      /* parse entire index */
      for (parNum=0;parNum<nParents;parNum++)
	{
	  /* get required parent info */
	  fread(&parKza,SINT,1,normBinLib);
	  fread(&nRxns,SINT,1,normBinLib);
	  fread(&junkLong,SLONG,1,normBinLib);
	  for (rxnNum=0;rxnNum<nRxns;rxnNum++)
	    {
	      /* get daughter info for each reaction */
	      fread(&daugKza,SINT,1,normBinLib);
	      fread(&emittedLen,SINT,1,normBinLib);
	      fread(emitted,1,emittedLen,normBinLib);
	      fread(&rxnOffset,SLONG,1,normBinLib);

	      /* save parent/daughter info, keeping only the first
		 reaction from each parent to each daughter */
	      daugList[daugKza].insert(ParentRxns::value_type(parKza,rxnOffset));
	    }
	}
    }
  
  /* copy binary file header: group boundaries and weights */
  copyHead();
  
  /* write the reaction list for each possible daughter */
  for (std::map<int,ParentRxns>::const_iterator daug = daugList.begin();
       daug != daugList.end(); ++daug)
    writeData(daug->first,daug->second);
  
}

    
